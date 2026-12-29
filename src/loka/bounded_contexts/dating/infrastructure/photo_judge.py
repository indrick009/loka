"""A dating photo looked at by a vision model on OpenRouter.

Sent inline (base64), as the menu reader does. Any failure accepts the photo
and is logged: an outage must not stop every profile at the photo step.
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import httpx

from loka.bounded_contexts.dating.domain.photo_check import (
    ADVICE,
    REASONS,
    SKIN_TONES,
    PhotoReading,
    PhotoVerdict,
)
from loka.shared.infrastructure import ai_health
from loka.shared.infrastructure.ai_usage import RecordUsage, tokens_of
from loka.shared.infrastructure.config.settings import AISettings
from loka.shared.infrastructure.logging import get_logger
from loka.shared.infrastructure.object_storage.media import MediaStoreError, S3MediaStorage

_logger = get_logger(__name__)
_MAX_BYTES = 6_000_000
_PROMPT = (
    "Tu vérifies la photo de profil d'un service de rencontre au Cameroun. Elle doit être "
    "une vraie photo de la personne elle-même : un adulte, visage bien visible, photo "
    "prise par elle ou un proche (selfie, photo de téléphone).\n"
    "ok = false, avec reason, si : AI = visage généré par IA (portrait carré parfaitement "
    "centré, peau trop lisse, arrière-plan flou ou déformé, artefacts, oreilles ou "
    "cheveux incohérents) ; STOCK = banque d'images, publicité, mannequin professionnel ; "
    "CELEBRITY = personne célèbre ; NO_FACE = pas de visage humain net (paysage, objet, "
    "animal, dos, silhouette lointaine), même dans le doute ; GROUP = plusieurs personnes "
    "sans savoir laquelle ; CHILD = un enfant ou une personne qui paraît mineure ; "
    "SCREENSHOT = capture d'écran de TikTok, Facebook, Instagram, WhatsApp ou d'un écran "
    "(boutons, icônes, cœurs, commentaires, filigrane, barre d'état, photo d'un écran) ; "
    "NOT_PHOTO = dessin, objet, image quelconque.\n"
    "Sinon ok = true. advice, si la photo est gardée mais mériterait d'être remplacée "
    "pour que ceux qui la recevront voient bien la personne : BLURRY (floue), DARK "
    "(trop sombre), FILTER (filtre fort), SMALL_FACE (visage trop petit, trop loin), "
    "SEVERAL (plusieurs personnes mais on voit laquelle) ; null si elle est bonne.\n"
    "contact = true si l'image montre un moyen de joindre quelqu'un (numéro, pseudo, QR "
    "code, e-mail, adresse précise).\n"
    "Lis aussi la personne, sans jugement, pour respecter les critères que d'autres "
    "membres donnent eux-mêmes (jamais montré à personne) : skin_tone = « claire », "
    "« brune » ou « noire » comme on le dit au Cameroun, ou null si on ne voit pas bien ; "
    "apparent_age = l'âge qu'elle paraît (nombre) ; look = 2 à 4 mots sur son allure "
    "(« élégant, souriant », « sportive, décontractée »).\n"
    "message : seulement si ok = false ou advice, une ou deux phrases à la personne, en "
    "{language}, chaleureuses, qui disent simplement ce qui ne va pas et invitent à "
    "envoyer une autre photo (pour un advice : « si tu peux », la photo est déjà gardée). "
    "Parle comme elle parle : {register}. Jamais de mot blessant sur son physique.\n"
    'Réponds en JSON : {{"ok": true|false, "reason": null, "advice": null, "contact": '
    'false, "skin_tone": null, "apparent_age": null, "look": null, "message": null}}.'
)
_SEX = {
    "HOMME": "La personne dit être un homme",
    "FEMME": "La personne dit être une femme",
}
_SEX_RULE = (
    "{said} : si la photo montre clairement une personne de l'autre sexe, ok = false "
    "avec OTHER_SEX."
)


# Before a match is confirmed and unlocked, no way to reach each other passes
# through a photo either (decision of 26 Nov 2026).
_CONTACT_PROMPT = (
    "Deux personnes qui se découvrent sur une app de rencontre n'ont pas encore le droit "
    "d'échanger leurs contacts. Cette image montre-t-elle, même en partie, un moyen de "
    "joindre ou de retrouver quelqu'un : numéro de téléphone (écrit, imprimé, à la main, "
    "en morceaux), pseudo ou QR code de WhatsApp, Facebook, Instagram, TikTok, Snapchat, "
    "Telegram, adresse e-mail, capture d'écran d'un profil ou d'une conversation, carte de "
    "visite, adresse précise ? Une simple photo de la personne ou d'un lieu sans tout "
    'cela n\'en montre pas. Réponds en JSON : {"contact": true} ou {"contact": false}.'
)


class OpenRouterPhotoJudge:
    def __init__(
        self, settings: AISettings, storage: S3MediaStorage, record: RecordUsage | None = None
    ) -> None:
        self._record = record
        self._settings = settings
        self._storage = storage

    async def check(
        self,
        object_key: str,
        *,
        sex: str | None = None,
        language: str = "fr",
        said: str | None = None,
    ) -> PhotoVerdict:
        try:
            data, content_type = await self._storage.get(object_key)
        except MediaStoreError as exc:
            _logger.warning("dating_photo_unreadable", error=str(exc))
            return PhotoVerdict(ok=True)
        if len(data) > _MAX_BYTES or not content_type.startswith("image/"):
            return PhotoVerdict(ok=True)
        image = f"data:{content_type};base64,{base64.b64encode(data).decode()}"
        prompt = _PROMPT.format(
            language="français" if language.startswith("fr") else "anglais",
            register=(
                f"elle vient d'écrire « {said[:200]} »"
                if said
                else "tutoie si elle tutoie, sinon reste simple et poli"
            ),
        )
        if sex in _SEX:
            prompt = f"{prompt} {_SEX_RULE.format(said=_SEX[sex])}"
        for model in dict.fromkeys((self._settings.default_model, self._settings.fallback_model)):
            payload = await self._call(model, prompt, image, max_tokens=400)
            if payload is not None and isinstance(payload.get("ok"), bool):
                verdict = _verdict(payload)
                _logger.info(
                    "dating_photo_checked",
                    ok=verdict.ok,
                    reason=verdict.reason,
                    advice=verdict.advice,
                    contact=verdict.contact,
                )
                return verdict
        _logger.warning("dating_photo_check_unavailable")
        return PhotoVerdict(ok=True)

    async def shows_contact(self, object_key: str) -> bool:
        """A photo sent in a talk that carries a way to reach the sender."""
        try:
            data, content_type = await self._storage.get(object_key)
        except MediaStoreError:
            return False
        if len(data) > _MAX_BYTES or not content_type.startswith("image/"):
            return False
        image = f"data:{content_type};base64,{base64.b64encode(data).decode()}"
        for model in dict.fromkeys((self._settings.default_model, self._settings.fallback_model)):
            payload = await self._call(model, _CONTACT_PROMPT, image)
            if payload is not None and isinstance(payload.get("contact"), bool):
                _logger.info("dating_photo_contact_checked", contact=payload["contact"])
                return bool(payload["contact"])
        return False

    async def _call(
        self, model: str, prompt: str, image: str, *, max_tokens: int = 200
    ) -> dict[str, Any] | None:
        body = {
            "model": model,
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": image}},
                    ],
                }
            ],
        }
        headers = {"Authorization": f"Bearer {self._settings.api_key.get_secret_value()}"}
        try:
            async with httpx.AsyncClient(base_url=self._settings.base_url, timeout=30) as client:
                started = time.monotonic()
                response = await client.post("/chat/completions", json=body, headers=headers)
            response.raise_for_status()
            ai_health.answered()
            data = response.json()
            await self._usage(model, data, started)
            content = str(data["choices"][0]["message"]["content"]).strip()
            parsed = json.loads(content.strip("`").removeprefix("json").strip())
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            ai_health.failed(exc)
            _logger.warning("dating_photo_judge_failed", model=model, error=type(exc).__name__)
            return None
        return parsed if isinstance(parsed, dict) else None

    async def _usage(self, model: str, data: Any, started: float) -> None:
        if self._record is None:
            return
        try:
            tokens_in, tokens_out = tokens_of(data)
            elapsed = int((time.monotonic() - started) * 1000)
            await self._record("dating_photo_check", model, tokens_in, tokens_out, elapsed)
        except Exception as exc:  # a ledger failure never costs the answer
            _logger.warning("ai_usage_not_recorded", error=type(exc).__name__)


def _verdict(payload: dict[str, Any]) -> PhotoVerdict:
    reason, advice = payload.get("reason"), payload.get("advice")
    tone, age = payload.get("skin_tone"), payload.get("apparent_age")
    look, message, contact = payload.get("look"), payload.get("message"), payload.get("contact")
    return PhotoVerdict(
        ok=bool(payload["ok"]),
        reason=reason if reason in REASONS else None,
        advice=advice if advice in ADVICE else None,
        contact=contact if isinstance(contact, bool) else None,
        reading=PhotoReading(
            skin_tone=tone if tone in SKIN_TONES else None,
            apparent_age=age if isinstance(age, int) and 12 <= age <= 99 else None,
            look=str(look).strip()[:60] if isinstance(look, str) and look.strip() else None,
        ),
        message=str(message).strip()[:400]
        if isinstance(message, str) and message.strip()
        else None,
    )

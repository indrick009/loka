"""Where a face stands between the most and the least liked of its sex.

A vision model sees three photos: the top, the bottom, then the one to place,
and gives a number from 1 (like the bottom) to 5 (like the top). Called once
per photo, never per proposal; any failure gives ``None`` and the rating
starts in the middle (see ``domain.rating``).
"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import httpx

from loka.shared.infrastructure import ai_health
from loka.shared.infrastructure.ai_usage import RecordUsage, tokens_of
from loka.shared.infrastructure.config.settings import AISettings
from loka.shared.infrastructure.logging import get_logger
from loka.shared.infrastructure.object_storage.media import MediaStoreError, S3MediaStorage

_logger = get_logger(__name__)
_MAX_BYTES = 6_000_000
_PROMPT = (
    "Service de rencontre au Cameroun. Trois photos de {who}. Les membres de l'autre "
    "sexe ont le plus aimé la personne de la photo 1 et le moins aimé celle de la photo "
    "2. Place la personne de la photo 3 sur cette échelle, telle que ces membres la "
    "verraient : 5 = aussi attirante que la photo 1, 1 = comme la photo 2. Juge "
    "l'allure d'ensemble (visage, soin, sourire, présentation), comme une personne "
    "d'ici, sans préjugé de teint. Réponds en JSON : {{\"note\": 3.5}}."
)
_WHO = {"HOMME": "trois hommes", "FEMME": "trois femmes"}


class FaceScale:
    def __init__(
        self, settings: AISettings, storage: S3MediaStorage, record: RecordUsage | None = None
    ) -> None:
        self._settings = settings
        self._storage = storage
        self._record = record

    async def place(self, sex: str, top: str, bottom: str, photo: str) -> float | None:
        images = [await self._image(key) for key in (top, bottom, photo)]
        if any(image is None for image in images):
            _logger.warning("dating_face_scale_no_photo")
            return None
        prompt = _PROMPT.format(who=_WHO.get(sex, "trois personnes"))
        for model in dict.fromkeys((self._settings.default_model, self._settings.fallback_model)):
            payload = await self._call(model, prompt, [i for i in images if i])
            note = payload.get("note") if payload else None
            if isinstance(note, int | float) and 1 <= note <= 5:
                return float(note)
            _logger.warning("dating_face_scale_no_note", model=model, said=str(payload)[:200])
        _logger.warning("dating_face_scale_unavailable")
        return None

    async def _image(self, key: str) -> str | None:
        if not key:
            return None
        try:
            data, content_type = await self._storage.get(key)
        except MediaStoreError:
            return None
        if len(data) > _MAX_BYTES or not content_type.startswith("image/"):
            return None
        return f"data:{content_type};base64,{base64.b64encode(data).decode()}"

    async def _call(self, model: str, prompt: str, images: list[str]) -> dict[str, Any] | None:
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for number, image in enumerate(images, start=1):
            content.append({"type": "text", "text": f"Photo {number} :"})
            content.append({"type": "image_url", "image_url": {"url": image}})
        body = {
            "model": model,
            "temperature": 0,
            "max_tokens": 400,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": content}],
        }
        headers = {"Authorization": f"Bearer {self._settings.api_key.get_secret_value()}"}
        try:
            async with httpx.AsyncClient(base_url=self._settings.base_url, timeout=60) as client:
                started = time.monotonic()
                response = await client.post("/chat/completions", json=body, headers=headers)
            response.raise_for_status()
            ai_health.answered()
            data = response.json()
            await self._usage(model, data, started)
            text = str(data["choices"][0]["message"]["content"]).strip()
            parsed = json.loads(text.strip("`").removeprefix("json").strip())
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            ai_health.failed(exc)
            _logger.warning("dating_face_scale_failed", model=model, error=type(exc).__name__)
            return None
        return parsed if isinstance(parsed, dict) else None

    async def _usage(self, model: str, data: Any, started: float) -> None:
        if self._record is None:
            return
        try:
            tokens_in, tokens_out = tokens_of(data)
            elapsed = int((time.monotonic() - started) * 1000)
            await self._record("dating_face_scale", model, tokens_in, tokens_out, elapsed)
        except Exception as exc:  # a ledger failure never costs the note
            _logger.warning("ai_usage_not_recorded", error=type(exc).__name__)

"""The dashboard at idia.enkofarm.tech/admin (owner, 29 Dec 2026).

One page (``page.html`` + ``app.js``) over a small JSON API. Every ``/api``
route except the login needs the session cookie; every change also needs the
``X-Idia`` header, which a form posted from another site cannot add.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel
from redis.asyncio import Redis

from loka.interfaces.http.admin import actions, queries, session
from loka.interfaces.http.container import Container, get_container
from loka.shared.infrastructure.composition import unit_of_work

router = APIRouter(prefix="/admin", include_in_schema=False)
_HERE = Path(__file__).parent
_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
    "frame-ancestors 'none'",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def _redis(container: Container) -> Redis:
    if container.redis is None:
        raise HTTPException(503, "redis indisponible")
    return container.redis


async def _admin(
    container: Annotated[Container, Depends(get_container)],
    idia_admin: Annotated[str | None, Cookie()] = None,
) -> str:
    number = await session.admin_of(_redis(container), idia_admin)
    if number is None:
        raise HTTPException(401, "connexion requise")
    return number


async def _change(
    number: Annotated[str, Depends(_admin)],
    x_idia: Annotated[str | None, Header()] = None,
) -> str:
    if x_idia != "1":
        raise HTTPException(403, "en-tête manquant")
    return number


Admin = Annotated[str, Depends(_admin)]
Change = Annotated[str, Depends(_change)]
Box = Annotated[Container, Depends(get_container)]


@router.get("")
@router.get("/")
async def page() -> FileResponse:
    return FileResponse(_HERE / "page.html", media_type="text/html", headers=_HEADERS)


@router.get("/app.js")
async def script() -> FileResponse:
    return FileResponse(_HERE / "app.js", media_type="text/javascript", headers=_HEADERS)


class Phone(BaseModel):
    phone: str


class Login(BaseModel):
    phone: str
    code: str


@router.post("/api/code")
async def ask_code(body: Phone, container: Box) -> dict[str, str]:
    await session.send_code(_redis(container), container.database, container.settings, body.phone)
    return {"message": "Si ce numéro est autorisé, un code vient d'être envoyé sur WhatsApp."}


@router.post("/api/login")
async def login(
    body: Login, container: Box, request: Request, response: Response
) -> dict[str, str]:
    token = await session.open_session(
        _redis(container), container.settings, body.phone, body.code
    )
    if token is None:
        raise HTTPException(401, "code invalide ou expiré")
    response.set_cookie(
        session.COOKIE,
        token,
        max_age=session.SESSION_SECONDS,
        httponly=True,
        secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
        samesite="strict",
        path="/admin",
    )
    return {"message": "connecté"}


@router.post("/api/logout")
async def logout(
    container: Box, response: Response, idia_admin: Annotated[str | None, Cookie()] = None
) -> dict[str, str]:
    await session.close_session(_redis(container), idia_admin)
    response.delete_cookie(session.COOKIE, path="/admin")
    return {"message": "déconnecté"}


@router.get("/api/overview")
async def overview(_: Admin, container: Box) -> dict[str, Any]:
    async with unit_of_work(container.database) as uow:
        return await queries.overview(uow.session, _redis(container))


@router.get("/api/holds")
async def holds(_: Admin, container: Box) -> list[dict[str, Any]]:
    return await queries.holds(_redis(container))


@router.get("/api/thread")
async def thread(phone: str, _: Admin, container: Box) -> dict[str, Any]:
    async with unit_of_work(container.database) as uow:
        return await queries.thread(uow.session, phone)


class Words(BaseModel):
    incident: str
    words: str


@router.post("/api/take")
async def take(body: Phone, _: Change, container: Box) -> dict[str, str]:
    answer = await actions.take(
        container.database, _redis(container), container.settings, body.phone
    )
    return {"message": answer}


@router.post("/api/command")
async def command(body: Words, _: Change, container: Box) -> dict[str, str]:
    if not body.words.strip():
        raise HTTPException(400, "message vide")
    answer = await actions.command(
        container.database, _redis(container), container.settings, body.incident, body.words
    )
    return {"message": answer}


@router.get("/api/payments")
async def payments(_: Admin, container: Box) -> dict[str, Any]:
    async with unit_of_work(container.database) as uow:
        return await queries.payments(uow.session, _redis(container))


class Operator(BaseModel):
    operator: str
    down: bool = False


@router.post("/api/operator")
async def operator(body: Operator, _: Change, container: Box) -> dict[str, str]:
    try:
        await actions.switch_operator(_redis(container), body.operator.upper(), down=body.down)
    except ValueError as exc:
        raise HTTPException(400, "opérateur inconnu") from exc
    return {"message": "ok"}


@router.post("/api/operator/forget")
async def forget(body: Operator, _: Change, container: Box) -> dict[str, str]:
    try:
        await actions.forget_waiting(_redis(container), body.operator.upper())
    except ValueError as exc:
        raise HTTPException(400, "opérateur inconnu") from exc
    return {"message": "liste vidée"}


@router.get("/api/services")
async def services(_: Admin, container: Box) -> list[dict[str, object]]:
    return await actions.services(container.database)


class Switch(BaseModel):
    key: str
    active: bool


@router.post("/api/service")
async def service(body: Switch, _: Change, container: Box) -> dict[str, str]:
    if not await actions.switch_service(container.database, body.key, active=body.active):
        raise HTTPException(404, "service inconnu")
    return {"message": "ok"}


class Block(BaseModel):
    phone: str
    reason: str = ""


@router.get("/api/blocked")
async def blocked(_: Admin, container: Box) -> list[dict[str, Any]]:
    async with unit_of_work(container.database) as uow:
        return await queries.blocked(uow.session)


@router.post("/api/block")
async def block(body: Block, _: Change, container: Box) -> dict[str, str]:
    if not await actions.block(container.database, body.phone, body.reason.strip()):
        raise HTTPException(404, "aucun membre à ce numéro")
    return {"message": "Bloqué : plus d'accès aux rencontres."}


@router.post("/api/unblock")
async def unblock(body: Phone, _: Change, container: Box) -> dict[str, str]:
    if not await actions.unblock(container.database, body.phone):
        raise HTTPException(404, "ce numéro n'est pas bloqué")
    return {"message": "Débloqué."}


@router.get("/api/ai")
async def ai(_: Admin, container: Box) -> dict[str, Any]:
    return await queries.ai_state(_redis(container))


@router.post("/api/ai/restore")
async def ai_restore(_: Change, container: Box) -> dict[str, str]:
    return {"message": await actions.restore_ai(_redis(container), container.settings)}

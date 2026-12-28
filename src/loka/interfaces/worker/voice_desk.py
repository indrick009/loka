"""Before a message is read: a voice note becomes the words it says.

Many members speak rather than type; « Je ne peux pas encore écouter les notes
vocales » sent them away (journal of 27 Dec 2026). The note is written out by
Whisper and the message is then read as if typed: every service gets text,
none needs its own voice path. Nothing changes when the key is missing or the
call fails: the note goes on as a note, as before.
"""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy import update

from loka.bounded_contexts.conversation.infrastructure.persistence.messaging_models import (
    InboundMessageRow,
)
from loka.shared.infrastructure.composition import unit_of_work
from loka.shared.infrastructure.config.settings import Settings
from loka.shared.infrastructure.conversation_log import journal
from loka.shared.infrastructure.db.engine import Database
from loka.shared.infrastructure.logging import get_logger
from loka.shared.infrastructure.object_storage.media import MediaStoreError, S3MediaStorage

_logger = get_logger(__name__)

# Whisper takes files up to 25 MB; a WhatsApp note of several minutes is far less.
_MAX_BYTES = 20 * 1024 * 1024
_TIMEOUT_SECONDS = 30.0


class VoiceDesk:
    def __init__(self, database: Database, settings: Settings) -> None:
        self._database = database
        self._ai = settings.ai
        self._storage = S3MediaStorage(settings.object_storage)

    async def transcribe(self, message_id: uuid.UUID) -> None:
        """Write the note's words into the message, when it is a voice note."""
        if not self._ai.transcribe_api_key.get_secret_value():
            return
        try:
            await self._transcribe(message_id)
        except Exception as exc:  # see the module docstring
            _logger.warning("voice_transcribe_failed", error=type(exc).__name__)

    async def _transcribe(self, message_id: uuid.UUID) -> None:
        async with unit_of_work(self._database) as uow:
            row = await uow.session.get(InboundMessageRow, message_id)
            if (
                row is None
                or row.message_kind != "AUDIO"
                or not row.media_object_key
                or (row.text or "").strip()
            ):
                return
            key, phone = row.media_object_key, row.sender_phone
        try:
            data, content_type = await self._storage.get(key)
        except MediaStoreError as exc:
            _logger.warning("voice_note_unreadable", error=str(exc))
            return
        if not data or len(data) > _MAX_BYTES:
            return
        # Stored as « .bin » by the gateway: a WhatsApp note is Ogg Opus.
        if not (content_type or "").startswith("audio/"):
            content_type = "audio/ogg"
        words = await self._whisper(data, content_type)
        if not words:
            return
        async with unit_of_work(self._database) as uow:
            # Read from here on as a typed message; the note itself stays stored.
            await uow.session.execute(
                update(InboundMessageRow)
                .where(InboundMessageRow.id == message_id)
                .values(text=words, message_kind="TEXT", media_object_key=None)
            )
            await uow.commit()
        journal("transcribed", phone, text=words)

    async def _whisper(self, data: bytes, content_type: str) -> str | None:
        extension = "mp3" if "mpeg" in content_type else content_type.split("/")[-1].split(";")[0]
        async with httpx.AsyncClient(
            base_url=self._ai.transcribe_base_url, timeout=_TIMEOUT_SECONDS
        ) as client:
            response = await client.post(
                "/audio/transcriptions",
                headers={
                    "Authorization": f"Bearer {self._ai.transcribe_api_key.get_secret_value()}"
                },
                data={"model": self._ai.transcribe_model, "response_format": "text"},
                files={"file": (f"note.{extension or 'ogg'}", data, content_type)},
            )
        if response.status_code != 200:
            _logger.warning("voice_transcribe_refused", status=response.status_code)
            return None
        words = response.text.strip()
        return words or None

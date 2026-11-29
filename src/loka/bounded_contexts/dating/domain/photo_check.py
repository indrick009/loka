"""Whether a dating photo is a real photo of the member: the port Dating asks.

The photo rule (no AI, no filter, no picture taken elsewhere) was only said;
an AI-generated face got through (journal of 24 Nov 2026, 19:27, « man+1.jpg »).

Since 29 Nov 2026 the same look also gives advice and a reading: a blurry or
dark photo is kept but the member is asked, once, for a better one, « de peur
de ne pas être bien interprété par ceux qui vont recevoir » ; and what the photo
shows (skin tone, apparent age, look) goes into the profile's traits, so that a
criterion a member states is honoured. That reading is never shown to anyone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

# Why a photo is refused, as the model names it.
# OTHER_SEX: a man registered with a woman's picture « comme modèle » was
# proposed to women (journal of 25 Nov 2026, 17:52, Al-harazi).
# SCREENSHOT: a capture of TikTok, Facebook, Instagram, WhatsApp (29 Nov 2026).
REASONS = (
    "AI", "STOCK", "CELEBRITY", "NO_FACE", "GROUP", "CHILD", "NOT_PHOTO", "OTHER_SEX",
    "SCREENSHOT",
)

# What makes a kept photo worth replacing: said once, never blocking.
ADVICE = ("BLURRY", "DARK", "FILTER", "SMALL_FACE", "SEVERAL")

# The skin tone as people say it here; matched against a member's wish.
SKIN_TONES = ("claire", "brune", "noire")


@dataclass(frozen=True, slots=True)
class PhotoReading:
    skin_tone: str | None = None
    apparent_age: int | None = None
    # A few words: « élégant, souriant », « sportif, décontracté ».
    look: str | None = None

    def traits(self) -> dict[str, str]:
        """As profile traits (see ``attributes``): only what was read."""
        read = {
            "teint": self.skin_tone,
            "age_apparent": str(self.apparent_age) if self.apparent_age else None,
            "allure": self.look,
        }
        return {key: value for key, value in read.items() if value}


@dataclass(frozen=True, slots=True)
class PhotoVerdict:
    ok: bool
    reason: str | None = None
    advice: str | None = None
    # A number, an account, a QR code: read in the same look; None when unknown.
    contact: bool | None = None
    reading: PhotoReading = field(default_factory=PhotoReading)
    # The model's own words to the member, for a refusal or an advice.
    message: str | None = None


class PhotoCheck(Protocol):
    async def check(
        self,
        object_key: str,
        *,
        sex: str | None = None,
        language: str = "fr",
        said: str | None = None,
    ) -> PhotoVerdict:
        """``sex`` is the one declared, HOMME or FEMME, when known; ``said`` the
        member's last words, for the register of the message.

        A model that cannot answer lets the photo through: nobody is blocked by it."""

    async def shows_contact(self, object_key: str) -> bool:
        """A photo carrying a number, an account, a QR code or an address. A model
        that cannot answer says ``False``: the text checks still apply."""

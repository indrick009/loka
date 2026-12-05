"""Previews of a design: smaller, and marked « idia » across the whole picture.

An image is reduced; a PDF shows its first page. The mark is repeated on a
slant over the picture, so no crop of it is a clean design: the original is
what the client gets once he chooses (``domain/preview``).
"""

from __future__ import annotations

import asyncio
import io
import uuid

from PIL import Image, ImageDraw, ImageFont

from loka.shared.infrastructure.logging import get_logger
from loka.shared.infrastructure.object_storage.media import S3MediaStorage

_logger = get_logger(__name__)

# Long side of the preview, in pixels: enough to judge, too small to print.
PREVIEW_SIDE = 640
JPEG_QUALITY = 55
MARK = "idia"

Font = ImageFont.FreeTypeFont | ImageFont.ImageFont


def _font(size: int) -> Font:
    for name in ("DejaVuSans-Bold.ttf", "Arial Bold.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _picture(data: bytes, content_type: str) -> Image.Image:
    if content_type == "application/pdf" or data[:5] == b"%PDF-":
        import pypdfium2 as pdfium  # type: ignore[import-untyped]

        document = pdfium.PdfDocument(data)
        try:
            page = document[0]
            width, height = page.get_size()
            scale = PREVIEW_SIDE / max(width, height, 1)
            rendered: Image.Image = page.render(scale=max(scale, 0.1)).to_pil()
            return rendered.convert("RGB")
        finally:
            document.close()
    return Image.open(io.BytesIO(data)).convert("RGB")


def watermarked(data: bytes, content_type: str) -> bytes:
    """The preview's JPEG bytes."""
    picture = _picture(data, content_type)
    picture.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE))
    width, height = picture.size
    side = int((width**2 + height**2) ** 0.5)
    layer = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    font = _font(max(18, side // 14))
    step_x, step_y = max(60, side // 4), max(40, side // 7)
    for row, y in enumerate(range(0, side, step_y)):
        for x in range(-step_x if row % 2 else 0, side, step_x):
            draw.text((x, y), MARK, font=font, fill=(255, 255, 255, 110))
            draw.text((x + 2, y + 2), MARK, font=font, fill=(0, 0, 0, 60))
    layer = layer.rotate(30, resample=Image.Resampling.BICUBIC)
    left, top = (side - width) // 2, (side - height) // 2
    layer = layer.crop((left, top, left + width, top + height))
    marked = Image.alpha_composite(picture.convert("RGBA"), layer).convert("RGB")
    out = io.BytesIO()
    marked.save(out, format="JPEG", quality=JPEG_QUALITY)
    return out.getvalue()


class WatermarkPreviews:
    def __init__(self, storage: S3MediaStorage) -> None:
        self._storage = storage

    async def make(self, original_key: str, *, request_id: uuid.UUID) -> str | None:
        try:
            data, content_type = await self._storage.get(original_key)
            preview = await asyncio.to_thread(watermarked, data, content_type)
            stored = await self._storage.put(
                preview, owner_id=request_id, prefix="services", content_type="image/jpeg"
            )
        except Exception as exc:  # an unreadable file: the provider is asked again
            _logger.warning("design_preview_failed", key=original_key, error=str(exc))
            return None
        return stored.object_key

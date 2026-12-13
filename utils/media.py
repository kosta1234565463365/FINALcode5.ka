# utils/media.py v1.1 CANON — белый список X5 + Магнит, альбомы ≤10, номера, водяные знаки
import io, logging
from urllib.parse import urlsplit

import aiohttp
from PIL import Image, ImageDraw, ImageFont

Image.MAX_IMAGE_PIXELS = 16_000_000
from aiogram.types import BufferedInputFile
from core.config import ALBUM_MAX, RADAR_PAGE_MAX

logger = logging.getLogger(__name__)

ALLOWED_SUFFIX = ("5ka.ru", "x5.ru", "x5.net", "magnit.ru", "magnit.com", "tander.ru")
MAX_BYTES = 5 * 1024 * 1024
WATERMARK = "@ckidkibot"


def allowed(url: str) -> bool:
    try:
        p = urlsplit(url)
        return p.scheme == "https" and any(
            p.hostname == s or p.hostname.endswith("." + s) for s in ALLOWED_SUFFIX)
    except Exception:
        return False


async def fetch_image(url: str) -> bytes | None:
    if not url or not allowed(url):
        return None
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status != 200:
                    return None
                if not (r.headers.get("Content-Type") or "").startswith("image"):
                    return None
                data = await r.content.read(MAX_BYTES + 1)
                return data if len(data) <= MAX_BYTES else None
    except Exception as e:
        logger.warning(f"[Media] fetch: {e}"); return None


def _font(size: int):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size)
    except Exception:
        return ImageFont.load_default()


def _placeholder(num: int) -> Image.Image:
    img = Image.new("RGB", (512, 512), (235, 235, 235))
    d = ImageDraw.Draw(img)
    d.text((200, 220), str(num), fill=(120, 120, 120), font=_font(96))
    return img


def number_image(raw: bytes | None, num: int, watermark: str = WATERMARK) -> io.BytesIO:
    try:
        img = Image.open(io.BytesIO(raw)).convert("RGB") if raw else _placeholder(num)
    except Exception:
        img = _placeholder(num)
    img.thumbnail((512, 512))
    d = ImageDraw.Draw(img)
    d.ellipse((8, 8, 64, 64), fill=(255, 200, 0))
    d.text((26 if num < 10 else 16, 18), str(num), fill=(0, 0, 0), font=_font(34))
    d.text((img.width - 130, img.height - 22), watermark, fill=(255, 255, 255), font=_font(14))
    out = io.BytesIO(); img.save(out, "JPEG", quality=85); out.seek(0)
    return out


async def build_album(items: list, start: int = 1, watermark: str = WATERMARK) -> list:
    """items: [{'img': url|None, ...}] → ≤10 BufferedInputFile с номерами."""
    out = []
    for i, it in enumerate(items[:ALBUM_MAX]):
        raw = await fetch_image(it.get("img") or "")
        buf = number_image(raw, start + i, watermark)
        out.append(BufferedInputFile(buf.getvalue(), filename=f"{start + i}.jpg"))
    return out


def pages(n: int, size: int = RADAR_PAGE_MAX) -> int:
    return max(1, (n + size - 1) // size)


def collage_3x3(raws: list) -> io.BytesIO:
    grid = Image.new("RGB", (1536, 1536), (255, 255, 255))
    for i, raw in enumerate(raws[:9]):
        try:
            im = Image.open(io.BytesIO(raw)).convert("RGB") if raw else _placeholder(i + 1)
        except Exception:
            im = _placeholder(i + 1)
        im.thumbnail((512, 512))
        grid.paste(im, ((i % 3) * 512, (i // 3) * 512))
    out = io.BytesIO(); grid.save(out, "JPEG", quality=85); out.seek(0)
    return out

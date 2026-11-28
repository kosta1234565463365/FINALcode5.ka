# utils/barcode.py v1.0 CANON — Code128 по PLU, только в RAM
import io, re
from PIL import Image
Image.MAX_IMAGE_PIXELS = 16_000_000  # защита от image-bomb
import barcode
from barcode.writer import ImageWriter

def code128_png(plu: str) -> io.BytesIO:
    plu = str(plu).strip()
    if not re.fullmatch(r"[A-Za-z0-9\-]{1,32}", plu):
        raise ValueError("bad plu")
    buf = io.BytesIO()
    barcode.get("code128", plu, writer=ImageWriter()).write(buf, options={
        "module_height": 15.0, "module_width": 0.4, "quiet_zone": 6.0,
        "font_size": 10, "text_distance": 5.0, "dpi": 200})
    buf.seek(0)
    return buf

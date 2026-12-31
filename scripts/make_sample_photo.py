"""Build the synthetic 'photographed handwritten repair log' used in demos/tests.

The content is synthetic demo data. Run:  python scripts/make_sample_photo.py
"""
from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "fixtures" / "sample_log_shift_b.jpg"


def _font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def main() -> None:
    random.seed(51)
    w, h = 1200, 900
    img = Image.new("RGB", (w, h), (238, 236, 228))
    d = ImageDraw.Draw(img)
    # paper edge shading + ruled lines
    for x in range(w):
        shade = int(6 * abs(x - w / 2) / (w / 2))
        if shade:
            d.line([(x, 0), (x, h)], fill=(238 - shade, 236 - shade, 228 - shade))
    for y in range(150, h - 60, 58):
        d.line([(70, y), (w - 70, y)], fill=(206, 214, 214), width=1)
    d.rectangle([(70, 40), (w - 70, h - 40)], outline=(150, 150, 145), width=2)

    f_head = _font(40)
    f_sub = _font(26)
    f_body = _font(31)

    d.text((110, 62), "REPAIR LOG  -  Line 2 / Station 51", font=f_head, fill=(26, 46, 58))
    d.line([(110, 112), (1090, 112)], fill=(26, 46, 58), width=2)

    rows = [
        ("Date: 17-12-2026", "Shift: B"),
        ("Asset: ST51-R2", "Alarm: AL-412"),
        ("Symptom: arm does not hold at brake release", ""),
        ("Measured at CN-04 pins 3-4: 19.4 V", ""),
        ("Cause: brake relay contact resistance", ""),
        ("Action: replaced relay P/N 4-1120-A, re-test passed", ""),
        ("Lot: 26K14", "Downtime: 23 min"),
        ("Safety hold: none", "Signed:  (redacted)"),
    ]
    y = 170
    for left, right in rows:
        jitter = random.randint(-2, 2)
        d.text((118 + jitter, y), left, font=f_body, fill=(20, 30, 50))
        if right:
            d.text((690 + jitter, y), right, font=f_body, fill=(20, 30, 50))
        y += 58

    # slight rotation + mild grain to look like a phone photo
    img = img.rotate(-1.2, expand=False, fillcolor=(225, 223, 215))
    pixels = img.load()
    for _ in range(14000):
        px, py = random.randrange(w), random.randrange(h)
        r, g, b = pixels[px, py]
        n = random.randint(-18, 18)
        pixels[px, py] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, b + n)))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT, "JPEG", quality=86)
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()

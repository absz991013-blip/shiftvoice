"""Build two extra synthetic 'photographed handwritten repair log' variants used in the
live demo video (same style as fixtures/sample_log_shift_b.jpg):

  fixtures/sample_log_smudged_lot.jpg    — part lot + safety line smudged  -> expected lane B
  fixtures/sample_log_38nm_conflict.jpg  — records 38 Nm at step 6         -> expected lane C

All content is synthetic demo data (no real names, signatures or records).
Run:  python scripts/make_variant_photos.py
"""
from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "fixtures"
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")  # DejaVuSans / DejaVuSans-Bold


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for cand in (FONT_DIR / name, Path.home() / ".local/share/fonts" / name):
        if cand.exists():
            return ImageFont.truetype(str(cand), size)
    return ImageFont.load_default()


def _paper(seed: int):
    random.seed(seed)
    w, h = 1200, 900
    img = Image.new("RGB", (w, h), (238, 236, 228))
    d = ImageDraw.Draw(img)
    for x in range(w):
        shade = int(6 * abs(x - w / 2) / (w / 2))
        if shade:
            d.line([(x, 0), (x, h)], fill=(238 - shade, 236 - shade, 228 - shade))
    for y in range(150, h - 60, 58):
        d.line([(70, y), (w - 70, y)], fill=(206, 214, 214), width=1)
    d.rectangle([(70, 40), (w - 70, h - 40)], outline=(150, 150, 145), width=2)
    return img, d, w, h


def _finish(img: Image.Image, out: Path, seed: int, angle: float = -1.2) -> None:
    random.seed(seed + 7)
    w, h = img.size
    img = img.rotate(angle, expand=False, fillcolor=(225, 223, 215))
    px = img.load()
    for _ in range(14000):
        x, y = random.randrange(w), random.randrange(h)
        r, g, b = px[x, y]
        n = random.randint(-18, 18)
        px[x, y] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, b + n)))
    img.save(out, "JPEG", quality=86)
    print("wrote", out, out.stat().st_size, "bytes")


def make_smudged() -> None:
    img, d, w, h = _paper(52)
    f_head, f_body = _font(40), _font(31)
    d.text((110, 62), "REPAIR LOG  -  Line 2 / Station 51", font=f_head, fill=(26, 46, 58))
    d.line([(110, 112), (1090, 112)], fill=(26, 46, 58), width=2)
    rows = [
        ("Date: 18-12-2026", "Shift: B"),
        ("Asset: ST51-R2", "Alarm: AL-412"),
        ("Symptom: arm sags at brake release", ""),
        ("Measured at CN-04 pins 3-4: 24 V", ""),
        ("Cause: brake coil?", ""),
        ("Action: coil measured, in spec", ""),
        ("Lot:", "Downtime: 18 min"),
        ("Safety hold:", "Signed:  (redacted)"),
    ]
    y = 170
    for left, right in rows:
        jit = random.randint(-2, 2)
        d.text((118 + jit, y), left, font=f_body, fill=(20, 30, 50))
        if right:
            d.text((690 + jit, y), right, font=f_body, fill=(20, 30, 50))
        y += 58

    smudge = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(smudge)
    blobs = [
        (300, 540, 190, 22),   # Cause value partly smudged
        (200, 656, 210, 24),   # Lot value illegible
        (300, 714, 230, 24),   # Safety hold value illegible
    ]
    for cx, cy, rx, ry in blobs:
        for _ in range(26):
            ox, oy = random.randint(-rx // 3, rx // 3), random.randint(-ry // 2, ry // 2)
            r = random.randint(10, 20)
            sd.ellipse([cx + ox - r, cy + oy - r, cx + ox + r, cy + oy + r], fill=(120, 118, 112, 150))
    smudge = smudge.filter(ImageFilter.GaussianBlur(5))
    img = Image.alpha_composite(img.convert("RGBA"), smudge).convert("RGB")
    _finish(img, OUT_DIR / "sample_log_smudged_lot.jpg", 52)


def make_conflict() -> None:
    img, d, w, h = _paper(53)
    f_head, f_body = _font(40), _font(31)
    d.text((110, 62), "REPAIR LOG  -  Line 2 / Station 51", font=f_head, fill=(26, 46, 58))
    d.line([(110, 112), (1090, 112)], fill=(26, 46, 58), width=2)
    rows = [
        ("Date: 19-12-2026", "Shift: B"),
        ("Asset: ST51-R2", "Alarm: AL-412"),
        ("Symptom: bracket bolt loose after tightening", ""),
        ("Measured: bracket bolt re-tightened to 38 Nm", ""),
        ("Step 6 torque applied: 38 Nm", ""),
        ("Cause: suspected e-coat compression", ""),
        ("Action: re-tightened bracket bolt to 38 Nm", ""),
        ("Lot: 26K14", "Downtime: 11 min"),
        ("Safety hold: none", "Signed:  (redacted)"),
    ]
    y = 170
    for left, right in rows:
        jit = random.randint(-2, 2)
        d.text((118 + jit, y), left, font=f_body, fill=(20, 30, 50))
        if right:
            d.text((690 + jit, y), right, font=f_body, fill=(20, 30, 50))
        y += 58
    _finish(img, OUT_DIR / "sample_log_38nm_conflict.jpg", 53)


if __name__ == "__main__":
    make_smudged()
    make_conflict()

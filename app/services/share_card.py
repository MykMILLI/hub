"""Share cards: a workout, personal record or win as a picture for Instagram, texts or the
family feed (1080 × 1350, the portrait size Instagram likes)."""
from __future__ import annotations

import io
import os

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

W, H = 1080, 1350
THEMES = {
    'workout': ((14, 116, 144), (88, 28, 135)), 'pr': ((217, 119, 6), (190, 24, 93)), 'goal': ((22, 163, 74), (13, 148, 136)),
    'streak': ((234, 88, 12), (185, 28, 28)), 'weight': ((37, 99, 235), (124, 58, 237)), 'photo': ((15, 23, 42), (30, 41, 59)),
    'note': ((79, 70, 229), (14, 116, 144)),
}
LABELS = {'workout': 'WORKOUT DONE', 'pr': 'NEW PERSONAL RECORD', 'goal': 'GOAL REACHED', 'streak': 'STREAK', 'weight': 'PROGRESS',
          'photo': 'PROGRESS', 'note': 'WIN'}
_FONTS = ('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', '/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf',
          '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf')


def font(size: int):
    for path in _FONTS:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def _gradient(a, b) -> Image.Image:
    top = Image.new('RGB', (1, 2))
    top.putpixel((0, 0), a)
    top.putpixel((0, 1), b)
    return top.resize((W, H), Image.BILINEAR)


def _wrap(draw, text: str, f, width: int, max_lines: int) -> list[str]:
    words, lines, line = (text or '').split(), [], ''
    for w in words:
        test = f'{line} {w}'.strip()
        if draw.textlength(test, font=f) <= width:
            line = test
        else:
            if line:
                lines.append(line)
            line = w
        if len(lines) == max_lines:
            break
    if line and len(lines) < max_lines:
        lines.append(line)
    if len(lines) == max_lines and ' '.join(lines) != ' '.join(words):
        lines[-1] = lines[-1].rstrip('.,') + '…'
    return lines


def render(kind: str, title: str, stats: list[tuple[str, str]], name: str, when: str, photo: bytes | None = None, brand: str = 'Home Hub') -> bytes:
    """PNG bytes. stats: up to four (value, label) pairs, e.g. ("34 min", "time")."""
    a, b = THEMES.get(kind, THEMES['note'])
    img = _gradient(a, b)
    if photo:
        try:
            pic = ImageOps.fit(ImageOps.exif_transpose(Image.open(io.BytesIO(photo))).convert('RGB'), (W, H))
            shade = Image.new('RGB', (W, H), (0, 0, 0))
            img = Image.blend(pic.filter(ImageFilter.GaussianBlur(1)), shade, 0.45)
        except Exception:
            pass
    d = ImageDraw.Draw(img)
    # soft rings for energy
    for r, alpha in ((520, 28), (380, 22), (250, 18)):
        ring = Image.new('L', (W, H), 0)
        ImageDraw.Draw(ring).ellipse((W - r - 60, -r // 2, W + r - 60, r + r // 2), outline=alpha, width=26)
        img.paste((255, 255, 255), (0, 0), ring)
    d = ImageDraw.Draw(img)
    pad = 84
    d.rounded_rectangle((pad, 120, pad + d.textlength(LABELS.get(kind, 'WIN'), font=font(34)) + 48, 182), radius=31, fill=(255, 255, 255))
    d.text((pad + 24, 128), LABELS.get(kind, 'WIN'), font=font(34), fill=a)
    y = 240
    for line in _wrap(d, title, font(92), W - 2 * pad, 4):
        d.text((pad, y), line, font=font(92), fill=(255, 255, 255))
        y += 108
    y = max(y + 40, 720)
    cols = stats[:4]
    if cols:
        box_w = (W - 2 * pad - 30) // 2
        for i, (value, label) in enumerate(cols):
            x0 = pad + (i % 2) * (box_w + 30)
            y0 = y + (i // 2) * 200
            panel = Image.new('L', (box_w, 170), 0)
            ImageDraw.Draw(panel).rounded_rectangle((0, 0, box_w - 1, 169), radius=36, fill=60)
            img.paste((255, 255, 255), (x0, y0), panel)
            d = ImageDraw.Draw(img)
            vf = font(64 if d.textlength(value, font=font(64)) < box_w - 60 else 46)
            d.text((x0 + 34, y0 + 26), value, font=vf, fill=(255, 255, 255))
            d.text((x0 + 34, y0 + 112), label.upper(), font=font(28), fill=(235, 235, 245))
    d.text((pad, H - 170), name, font=font(48), fill=(255, 255, 255))
    d.text((pad, H - 110), when, font=font(32), fill=(225, 225, 240))
    tag = f'{brand} Fitness'
    d.text((W - pad - d.textlength(tag, font=font(30)), H - 104), tag, font=font(30), fill=(225, 225, 240))
    out = io.BytesIO()
    img.save(out, 'PNG', optimize=True)
    return out.getvalue()

"""Собирает баннер бала (1500×480) из вырезанного персонажа: фон, рамка, заголовок и подпись.

Персонаж — PNG/WebP с прозрачностью или картинка на зелёном фоне (фон вырежется сам).

    python tools/story_banner.py персонаж.png winter_art/defeat3.jpg "ПОБЕДА НАД КОРОЛЕВОЙ" "Двор отстоял бал"
    python tools/story_banner.py agata.png winter_art/tracker_end.jpg "АГАТА" "Фонарь снова горит" --bg courtyard
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
W, H = 1500, 480
LINE = (157, 176, 198)        # рамка и разделитель
CREAM = (248, 240, 222)       # заголовок
SUB = (190, 204, 222)         # подпись
TEXT_X0, TEXT_X1 = 485, 1437  # колонка текста справа от персонажа
CHAR_BOX = (18, 16, 478, 468)  # куда вписывается персонаж (низ стоит на рамке)


def cut_green(im):
    """RGBA из картинки на зелёном фоне; если у картинки уже есть прозрачность — как есть."""
    im = im.convert("RGBA")
    if im.getchannel("A").getextrema()[0] < 250:
        return im
    px = np.asarray(im.convert("RGB")).astype(np.float32)
    dominance = px[..., 1] - np.maximum(px[..., 0], px[..., 2])
    # кромка — до 6 px от чистого фона: там зеленоватые пиксели — это смесь с фоном (шерсть, волосы)
    # и они делаются полупрозрачными; глубже в фигуре зелень настоящая (остролист) и не трогается
    background = Image.fromarray(((dominance > 120) * 255).astype(np.uint8))
    edge = np.asarray(background.filter(ImageFilter.MaxFilter(13))) > 0
    alpha = np.where(edge, np.clip((130 - dominance) * 255 / 120, 0, 255),
                     np.clip((170 - dominance) * 255 / 80, 0, 255))
    bg = np.median(px[:8, :8].reshape(-1, 3), axis=0)
    a = np.clip(alpha / 255, 1e-3, 1)[..., None]
    fixed = np.clip(np.where(a < 1, (px - (1 - a) * bg) / a, px), 0, 255)
    edge |= dominance > 40
    r, b = fixed[..., 0], fixed[..., 2]
    # на кромке зелёный не выше среднего красного и синего: свечение остаётся белёсым, а не бирюзовым
    cap = np.minimum(np.maximum(r, b), (r + b) / 2 + 10)
    fixed[..., 1] = np.where(edge, np.minimum(fixed[..., 1], cap), fixed[..., 1])
    # срезаем 1 px полупрозрачной каймы — в ней сидит оливковый ореол
    alpha = np.asarray(Image.fromarray(alpha.astype(np.uint8)).filter(ImageFilter.MinFilter(3))
                       .filter(ImageFilter.GaussianBlur(0.6))).astype(np.float32)
    return Image.fromarray(np.dstack([fixed, alpha]).astype(np.uint8), "RGBA")


def plate():
    """Тёмно-синяя подложка как у баннеров противников."""
    t = np.linspace(0, 1, W)[None, :, None]
    left, right = np.array([25, 39, 68]), np.array([11, 14, 29])
    grad = left + (right - left) * t
    return Image.fromarray(np.repeat(grad, H, axis=0).astype(np.uint8), "RGB")


def courtyard():
    """Двор замка, притемнённый под текст, как у баннеров Агаты и Мирры."""
    with Image.open(ROOT / "winter_art" / "courtyard.jpg") as yard:
        px = np.asarray(yard.convert("RGB").resize((W, H), Image.LANCZOS)).astype(np.float32)
    return Image.fromarray(np.clip(px * 0.42 + (0, 3, 15), 0, 255).astype(np.uint8), "RGB")


def _font(name, size):
    return ImageFont.truetype(str(ROOT / "fonts" / name), size)


def _fit(draw, text, name, size, room):
    font = _font(name, size)
    while size > 20 and draw.textlength(text, font=font) > room:
        size -= 2
        font = _font(name, size)
    return font


def _diamond(d, x, y, r, fill):
    d.polygon([(x, y - r), (x + r, y), (x, y + r), (x - r, y)], fill=fill)


def compose(char, title, subtitle, bg="plate", zoom=None):
    img = courtyard() if bg == "courtyard" else plate()
    char = cut_green(char)
    char = char.crop(char.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox())
    x0, y0, x1, y1 = CHAR_BOX
    # высокую фигуру вписываем по ширине и срезаем ноги рамкой (как на старых баннерах — по бёдра);
    # zoom — во сколько раз крупнее, чем «целиком по высоте», если важное ниже пояса (щит, ладонь)
    fit_h = (y1 - y0) / char.height
    scale = min((x1 - x0) * 0.94 / char.width, fit_h * (zoom or 1.6))
    scale = max(scale, fit_h)
    char = char.resize((round(char.width * scale), round(char.height * scale)), Image.LANCZOS)
    char = char.crop((0, 0, char.width, min(char.height, y1 - y0 - 6)))   # сверху поле 6 px
    pos = ((x0 + x1 - char.width) // 2, y1 - char.height)
    # мягкая тень за персонажем, чтобы он не «висел» на фоне
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    shadow.paste((5, 8, 18, 150), pos, char.getchannel("A"))
    img = img.convert("RGBA")
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)))
    img.alpha_composite(char, pos)

    cx = (TEXT_X0 + TEXT_X1) // 2
    d = ImageDraw.Draw(img)
    f1 = _fit(d, title, "cormorant-sc-700.ttf", 104, TEXT_X1 - TEXT_X0)
    f2 = _fit(d, subtitle, "cormorant-sc-600.ttf", 44, TEXT_X1 - TEXT_X0)
    texts = (((cx, 222), title, f1, CREAM), ((cx, 336), subtitle, f2, SUB))
    if bg == "courtyard":   # на пёстром фоне — тёмный ореол под текстом
        glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
        g = ImageDraw.Draw(glow)
        for xy, text, font, _ in texts:
            g.text(xy, text, font=font, fill=(4, 8, 20, 230), anchor="ms", stroke_width=6)
        img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(10)))
    d = ImageDraw.Draw(img)
    for xy, text, font, fill in texts:
        d.text(xy, text, font=font, fill=fill, anchor="ms")
    d.line([(TEXT_X0, 265), (TEXT_X1, 265)], fill=LINE, width=2)
    _diamond(d, cx, 265, 6, LINE)
    d.rectangle((10, 10, W - 11, H - 11), outline=LINE, width=2)
    for x, y in ((10, 10), (W - 11, 10), (10, H - 11), (W - 11, H - 11)):
        _diamond(d, x, y, 7, LINE)
    return img.convert("RGB")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("char")
    p.add_argument("out")
    p.add_argument("title")
    p.add_argument("subtitle")
    p.add_argument("--bg", choices=("plate", "courtyard"), default="plate")
    p.add_argument("--zoom", type=float, help="1 — фигура целиком, 1.3 — чуть крупнее; по умолчанию по бёдра")
    a = p.parse_args()
    with Image.open(a.char) as char:
        compose(char, a.title, a.subtitle, a.bg, a.zoom).save(a.out, quality=92)
    print("saved", a.out)


if __name__ == "__main__":
    main()

"""Собирает баннер из вырезанного персонажа: фон, рамка, заголовок и подпись — всё по центру колонки.

Персонаж — PNG/WebP с прозрачностью или картинка на зелёном фоне (фон вырежется сам).
Темы: court — красно-золотые баннеры двора (1200×400, banners/), plate и courtyard — зимний бал (1500×480).

    python tools/story_banner.py персонаж.png winter_art/defeat3.jpg "ПОБЕДА НАД КОРОЛЕВОЙ" "Двор отстоял бал"
    python tools/story_banner.py agata.png winter_art/tracker_end.jpg "АГАТА" "Фонарь снова горит" --bg courtyard
    python tools/story_banner.py chars/quests.webp banners/quests.jpg "ПОРУЧЕНИЯ" "Еженедельные задания двора" --bg court
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
CREAM = (248, 240, 222)       # заголовок
WINTER = {
    "size": (1500, 480),
    "line": (157, 176, 198),     # рамка и разделитель
    "gem": (157, 176, 198),      # ромбы
    "title": CREAM,
    "sub": (190, 204, 222),
    "column": (485, 1437),       # колонка текста справа от персонажа
    "char_box": (18, 16, 478, 468),  # куда вписывается персонаж (низ стоит на рамке)
    "title_font": (104, 222),    # кегль, базовая линия
    "sub_font": (44, 336),
    "divider": 265,
    "shadow": (5, 8, 18, 150),
    "zoom": 1.6,                 # высокие фигуры — по бёдра
}
COURT = {
    "size": (1200, 400),
    "line": (170, 128, 60),
    "gem": (222, 178, 98),
    "title": (246, 234, 212),
    "sub": (216, 174, 106),
    "column": (440, 1150),
    "char_box": (24, 20, 404, 390),
    "title_font": (96, 192),
    "sub_font": (38, 284),
    "divider": 228,
    "shadow": (18, 2, 6, 170),
    "zoom": 1.0,                 # вырезки двора уже по пояс — целиком по высоте
    "fit_divider": True,         # линия по длине надписи, а не на всю колонку
    "title_shadow": True,
    "trim_bottom": True,
}
# JPEG без цветовой субдискретизации: на красном фоне 4:2:0 даёт «пиксельные» края фигур
JPEG = {"quality": 95, "subsampling": 0}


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


def plate(W=1500, H=480):
    """Тёмно-синяя подложка как у баннеров противников."""
    t = np.linspace(0, 1, W)[None, :, None]
    left, right = np.array([25, 39, 68]), np.array([11, 14, 29])
    grad = left + (right - left) * t
    return Image.fromarray(np.repeat(grad, H, axis=0).astype(np.uint8), "RGB")


def courtyard(W=1500, H=480):
    """Двор замка, притемнённый под текст, как у баннеров Агаты и Мирры."""
    with Image.open(ROOT / "winter_art" / "courtyard.jpg") as yard:
        px = np.asarray(yard.convert("RGB").resize((W, H), Image.LANCZOS)).astype(np.float32)
    return Image.fromarray(np.clip(px * 0.42 + (0, 3, 15), 0, 255).astype(np.uint8), "RGB")


def court(W=1200, H=400):
    """Бордовый бархат двора: свет за персонажем слева, к правому краю почти чёрный."""
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    glow = np.exp(-((x - 250) / 560) ** 2 - ((y - H * 0.52) / 400) ** 2)[..., None]
    light, dark = np.array([96, 18, 28]), np.array([14, 4, 7])
    px = dark + (light - dark) * glow
    px += np.random.default_rng(7).normal(0, 1.2, px.shape)   # лёгкое зерно — без полос в JPEG
    return Image.fromarray(np.clip(px, 0, 255).astype(np.uint8), "RGB")


BACKGROUNDS = {"plate": (plate, WINTER), "courtyard": (courtyard, WINTER), "court": (court, COURT)}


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
    make_bg, t = BACKGROUNDS[bg]
    W, H = t["size"]
    img = make_bg(W, H)
    char = cut_green(char)
    char = char.crop(char.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox())
    if t.get("trim_bottom"):
        # низ фигуры — последняя «сплошная» строка; ниже бывают щель и обрывки старого фона,
        # из-за которых персонаж не доставал до рамки
        a = np.asarray(char.getchannel("A"))
        solid = np.nonzero((a > 250).sum(axis=1) > a.shape[1] * 0.2)[0]
        if len(solid):
            char = char.crop((0, 0, char.width, solid[-1] + 1))
    x0, y0, x1, y1 = t["char_box"]
    # высокую фигуру вписываем по ширине и срезаем ноги рамкой (как на старых баннерах — по бёдра);
    # zoom — во сколько раз крупнее, чем «целиком по высоте», если важное ниже пояса (щит, ладонь)
    fit_h = (y1 - y0) / char.height
    scale = min((x1 - x0) * 0.94 / char.width, fit_h * (zoom or t["zoom"]))
    scale = max(scale, fit_h)
    char = char.resize((round(char.width * scale), round(char.height * scale)), Image.LANCZOS)
    # после сильного уменьшения (в 3 раза) возвращаем резкость, иначе лицо «мылится»
    sharp = char.convert("RGB").filter(ImageFilter.UnsharpMask(radius=1, percent=45, threshold=2))
    sharp.putalpha(char.getchannel("A"))
    char = sharp
    char = char.crop((0, 0, char.width, min(char.height, y1 - y0 - 6)))   # сверху поле 6 px
    pos = ((x0 + x1 - char.width) // 2, y1 - char.height)
    # мягкая тень за персонажем, чтобы он не «висел» на фоне
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    shadow.paste(t["shadow"], pos, char.getchannel("A"))
    img = img.convert("RGBA")
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)))
    img.alpha_composite(char, pos)

    cx0, cx1 = t["column"]
    cx = (cx0 + cx1) // 2
    d = ImageDraw.Draw(img)
    f1 = _fit(d, title, "cormorant-sc-700.ttf", t["title_font"][0], cx1 - cx0)
    f2 = _fit(d, subtitle, "cormorant-sc-600.ttf", t["sub_font"][0], cx1 - cx0)
    texts = (((cx, t["title_font"][1]), title, f1, t["title"]), ((cx, t["sub_font"][1]), subtitle, f2, t["sub"]))
    if bg == "courtyard":   # на пёстром фоне — тёмный ореол под текстом
        glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
        g = ImageDraw.Draw(glow)
        for xy, text, font, _ in texts:
            g.text(xy, text, font=font, fill=(4, 8, 20, 230), anchor="ms", stroke_width=6)
        img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(10)))
    if t.get("title_shadow"):   # заголовок чуть «приподнят» над бархатом
        drop = Image.new("RGBA", img.size, (0, 0, 0, 0))
        (x, y), text, font, _ = texts[0]
        ImageDraw.Draw(drop).text((x + 3, y + 4), text, font=font, fill=(10, 0, 3, 210), anchor="ms")
        img.alpha_composite(drop.filter(ImageFilter.GaussianBlur(3)))
    d = ImageDraw.Draw(img)
    for xy, text, font, fill in texts:
        d.text(xy, text, font=font, fill=fill, anchor="ms")
    y = t["divider"]
    if t.get("fit_divider"):    # линия симметрична центру и чуть длиннее самой длинной надписи
        half = min(max(d.textlength(title, font=f1), d.textlength(subtitle, font=f2)) / 2 + 60, (cx1 - cx0) / 2)
        lx0, lx1 = round(cx - half), round(cx + half)
        d.line([(lx0, y), (lx1, y)], fill=t["line"], width=2)
        for x in (lx0, lx1):
            _diamond(d, x, y, 4, t["gem"])
        _diamond(d, cx, y, 6, t["gem"])
    else:
        d.line([(cx0, y), (cx1, y)], fill=t["line"], width=2)
        _diamond(d, cx, y, 6, t["gem"])
    d.rectangle((10, 10, W - 11, H - 11), outline=t["line"], width=2)
    for x, y in ((10, 10), (W - 11, 10), (10, H - 11), (W - 11, H - 11)):
        _diamond(d, x, y, 7, t["gem"])
    return img.convert("RGB")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("char")
    p.add_argument("out")
    p.add_argument("title")
    p.add_argument("subtitle")
    p.add_argument("--bg", choices=tuple(BACKGROUNDS), default="plate")
    p.add_argument("--zoom", type=float, help="1 — фигура целиком по высоте, больше — крупнее (низ срежет рамка)")
    a = p.parse_args()
    with Image.open(a.char) as char:
        compose(char, a.title, a.subtitle, a.bg, a.zoom).save(a.out, **JPEG)
    print("saved", a.out)


if __name__ == "__main__":
    main()

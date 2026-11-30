"""Пересобирает баннеры сюжета бала из chars/story_<имя>.webp в winter_art/<имя>.jpg.

    python tools/build_story.py              # все
    python tools/build_story.py defeat0      # один
Подписи и крупность (zoom) — в JOBS ниже.
"""
import sys
from pathlib import Path

from PIL import Image

import story_banner as sb

ROOT = Path(__file__).resolve().parents[1]
JOBS = {
    "defeat0": ("СТРАЖ ПОВЕРЖЕН", "Ворота ваши", "plate", 1.2),
    "defeat1": ("ВОЛК ОТСТУПИЛ", "Его следы провожают гостей", "plate", None),
    "defeat2": ("КРАМПУС СДАЛСЯ", "Пусть у двора будет праздник", "plate", 1.1),
    "defeat3": ("ПОБЕДА НАД КОРОЛЕВОЙ", "Двор отстоял Бал зимней луны", "plate", None),
    "tracker_end": ("АГАТА", "Фонарь снова горит", "courtyard", None),
    "jeweler_brooch": ("МИРРА", "Брошь «Первая зимняя луна»", "courtyard", None),
}

for name in sys.argv[1:] or JOBS:
    title, sub, bg, zoom = JOBS[name]
    with Image.open(ROOT / "chars" / f"story_{name}.webp") as im:
        sb.compose(im, title, sub, bg, zoom).save(ROOT / "winter_art" / f"{name}.jpg", quality=92)
    print("ok", name)

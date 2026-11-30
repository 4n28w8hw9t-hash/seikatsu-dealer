"""Меню и игровые страницы Бала зимней луны."""

import asyncio
from functools import lru_cache
from pathlib import Path

import discord
from PIL import Image

from . import snow_court, snowballs as s, winter_state as w
from .core import _B, _G, _OK, BUTTONS, bot, btn, reply
from .winter_snow import snowfall

ART = Path(__file__).resolve().parents[1] / "winter_art"
ACTIONS = {
    "ball": ("Бал зимней луны", "🌙", "ball"),
    "rules": ("Как играть", "📖", "rules"),
    "calendar": ("Календарь", "📅", "calendar"),
    "remind": ("Напоминания", "🔔", "remind"),
    "wintertop": ("Зимний топ", "🏆", "wintertop"),
    "santa": ("Тайный Санта", "🎁", "santa"),
    "game": ("Загадка дня", "🃏", "game"),
    "pair": ("Парное поручение", "💍", "mittens"),
    "pairday": ("Выполнить свою часть", "💍", "mittens"),
    "gifts": ("Мои награды", "🎖️", "crown"),
    "claim": ("Открыть сундук", "🎁", "winter_chest"),
    "dress": ("Оформление", "🖼️", "dress"),
    "classic": ("Дворцовая", "🏰", "card"),
    "hall": ("Лунный зал", "🌙", "card"),
    "night": ("Северная ночь", "🌌", "card"),
    "yard": ("Заснеженный двор", "🏔️", "yard"),
    "bare": ("Без рамки", "◯", "frame_bare"),
    "frost": ("Иней", "❄️", "frame_frost"),
    "crown": ("Серебряный венец", "👑", "crown"),
    "lace": ("Морозное кружево", "❄️", "lace"),
    "aurora": ("Северное сияние", "🌌", "aurora"),
    "ballroom": ("Хрустальный зал", "💎", "ballroom"),
    "throne": ("Трон Метели", "👑", "throne"),
    "archive": ("Летопись", "📜", "ball"),
}
# Кнопки из уже отправленных сообщений прежних версий бала.
ALIASES = {"raid": "siege", "strike": "siege", "counter": "siege", "shop": "store", "buy": "store", "offer": "santa"}
for keepsake, (label, icon, _) in w.SANTA.items():
    BUTTONS["wb:wrap_" + keepsake] = (label, "🎁", icon, _B)
for action, (label, emoji, icon) in ACTIONS.items():
    BUTTONS["wb:" + action] = (
        label,
        emoji,
        "season_archive" if action == "archive" else "wb_" + icon,
        _OK if action in ("claim", "pairday") else _B,
    )
for old in ALIASES:
    BUTTONS["wb:" + old] = ("Бал зимней луны", "🌙", "wb_ball", _B)
for i in range(3):
    BUTTONS[f"wb:answer{i}"] = ("Ответ", "❄️", "wb_game", _G)

SKIN_KEYS, FRAME_KEYS = w.SKIN_LOOKS, w.FRAME_LOOKS
LOOKS = {
    "classic": "всегда доступна",
    "hall": "бросать снежки в осаде в трёх разных неделях",
    "bare": "всегда доступно",
    "frost": "первый бросок снежка в осаде",
    "crown": "знаки всех четырёх недель осады",
    **{k: f"Лавка бала · {price} ❄" for k, (_, price, kind) in s.SHOP.items() if kind != "pair"},
}
PAGES = {
    **{"wrap_" + key: "santa" for key in w.SANTA},
    "pairday": "pair",
    "claim": "gifts",
    **{k: "dress" for k in SKIN_KEYS + FRAME_KEYS},
    **{f"answer{i}": "game" for i in range(3)},
}
PAIR_TASKS = (
    "Зажгите два фонаря на мосту.",
    "Разнесите приглашения в два крыла дворца.",
    "Украсьте ель двумя лунными звёздами.",
)
SKINS = {"": "Дворцовая", "hall": "Лунный зал", "night": "Северная ночь", "yard": "Заснеженный двор",
         "ballroom": "Хрустальный зал", "throne": "Трон Королевы Метели"}
FRAMES = {"": "без рамки", "frost": "Иней", "crown": "Серебряный венец",
          "lace": "Морозное кружево", "aurora": "Северное сияние"}
RULES = (
    "**❄ Снежинки** — валюта бала. На них покупают оформление и кольца в **Лавке бала**. "
    "Лавка работает до 10 января включительно, потом непотраченные снежинки сгорают.",
    "",
    "**Каждый день** (всё обновляется в полночь по Москве)",
    "• **Осада** — 5 снежков. Бросок даёт 5 ❄, точный ещё 3 ❄ и урон боссу. "
    "Куда целиться, подсказывает строка над целями.",
    f"• **Загадка дня** — верный ответ {w.RIDDLE_REWARD[0]} ❄, неверный {w.RIDDLE_REWARD[1]} ❄.",
    f"• **Бонус дня** — брось все 5 снежков и ответь на загадку: ещё {w.DAILY_BONUS} ❄.",
    f"• **Снежная дуэль** — вызови друга. Победа даёт {s.DUEL_REWARD} ❄ один раз в день, снежки не тратятся.",
    "-# Кто каждый день проходит осаду и загадку, к концу бала соберёт снежинки на всё оформление лавки.",
    "",
    "**Раз в неделю**",
    "• **Босс недели** — весь двор бьёт одного босса. Если общий урон дойдёт до цели, "
    "каждый, кто бросал на этой неделе, получит знак для витрины.",
    "• **Журнал Следопыта** — новая глава-загадка, +10 ❄. За четыре главы ювелир сделает брошь.",
    "",
    "**Подарки**",
    "• **Тайный Санта** — до 31 декабря выбери подарок, 1 января получишь подарок от другого гостя. Бесплатно.",
    "• **Дар Принцессы** — 1–10 января каждый забирает 250 монет и 25 ❄.",
    "• **Финальный сундук** — 1 000 монет каждому, кто хоть раз бросал снежки в осаде.",
    "",
    "**Для пар** — Кольца Зимней луны можно получить бесплатно за 3 дня «Парного поручения» "
    f"или купить в лавке ({s.SHOP['rings'][1]} ❄, а после «Прикрой меня» — {s.RINGS_DISCOUNT} ❄).",
    "",
    "**Оформление по редкости** — ⚪ обычное меняет фон и цвет карточки, 🟣 эпическое добавляет "
    "фон на всю карточку и эффекты, 🟠 легендарное меняет карточку целиком вместе с рамками.",
)


@lru_cache(maxsize=12)
def snow_banner(key):
    with Image.open(ART / (key + ".jpg")) as image:
        return snowfall(image)


async def send_page(inter, lines, banner, rows):
    await reply(
        inter,
        embed=discord.Embed(description="\n".join(lines), color=0x9FBED9),
        image=("winter.gif", await asyncio.to_thread(snow_banner, banner)),
        rows=rows,
        nav=False,
        key=None,
        allowed_mentions=discord.AllowedMentions.none(),
    )


async def reminder_on(g, u):
    return bool(await w.first(bot.db, "SELECT enabled FROM winter26_reminders WHERE g=? AND u=?", (g, u)))


async def info_page(inter, key, day):
    """Страницы, доступные и до открытия бала: правила, календарь, топ, напоминания."""
    g, u = inter.guild_id, inter.user.id
    notice = ""
    if key == "remind":
        async with bot.transaction() as db:
            await db.execute(
                "INSERT INTO winter26_reminders(g,u,enabled) VALUES(?,?,1) "
                "ON CONFLICT(g,u) DO UPDATE SET enabled=1-enabled",
                (g, u),
            )
        notice = (
            "**Напоминания включены.** Если к 18:00 по Москве снежки или загадка дня останутся нетронутыми, "
            "бот напишет в личные сообщения."
            if await reminder_on(g, u)
            else "**Напоминания выключены.**"
        )
        key = "rules"
    rows_back = ["wb:ball", "menu"] if day >= w.START else ["menu"]
    if key == "rules":
        lines = ["## Как устроен бал", *RULES]
        label = "Выключить напоминания" if await reminder_on(g, u) else "Напоминать в ЛС"
        rows = [["wb:calendar", btn("wb:remind", label)], rows_back]
        banner = "ball"
    elif key == "calendar":
        lines = ["## Календарь бала", *w.calendar_lines(day), "", "-# Все даты — по Москве, новый день начинается в 00:00."]
        rows = [["wb:rules"], rows_back]
        banner = "archive"
    else:
        result = await w.rows(
            bot.db,
            "SELECT u, SUM(damage) d FROM winter26_raids WHERE g=? GROUP BY u HAVING d>0 ORDER BY d DESC, u",
            (g,),
        )
        lines = ["## Зимний топ · урон по боссам"]
        medals = ("🥇", "🥈", "🥉")
        for place, (uid, damage) in enumerate(result[:10], 1):
            lines.append(f"{medals[place - 1] if place <= 3 else f'`{place:>2}`'} <@{uid}> · **{damage}** урона")
        if not result:
            lines.append("Пока никто не попал по боссу. Первый точный бросок — шанс оказаться на вершине.")
        mine = next((i for i, (uid, _) in enumerate(result, 1) if uid == u), None)
        if mine and mine > 10:
            lines.append(f"\nТвоё место · **{mine}** из {len(result)} · {result[mine - 1][1]} урона")
        lines.append("-# Урон идёт только от точных бросков в осаде.")
        rows = [["wb:siege"] if w.stage(day) is not None else [], rows_back]
        banner = "siege"
    if notice:
        lines.insert(0, notice)
    await send_page(inter, lines, banner, [r for r in rows if r])


async def show(inter, key="ball"):
    day = w.today()
    idx = w.stage(day)
    g, u = inter.guild_id, inter.user.id
    if g is None:
        return await reply(inter, "Бал проходит на сервере.", nav=False, key=None)
    key, _, stamp = key.partition("@")
    key = ALIASES.get(key, key)
    if key in ("rules", "calendar", "remind", "wintertop"):
        return await info_page(inter, key, day)
    if day < w.START:
        invitation = discord.Embed(description=(
            "**Глашатай разворачивает грамоту с печатью Принцессы.**\n"
            "«Знатных господ и добрых гостей зовём на Бал зимней луны. В полночь караул отворит врата: "
            "на площади начнётся снежная осада, а в зале зажгут огни и развернут ярмарку даров».\n\n"
            "**Открытие — 15 декабря в 00:00 по Москве.**\n"
            "-# Четыре недели осады, загадки, дуэли, Тайный Санта и подарки. Правила и даты — по кнопкам ниже."),
            color=0xC8AB71)
        return await reply(inter, embed=invitation, image=("invitation.jpg", str(ART / "invitation.jpg")),
                           rows=[["wb:rules", "wb:calendar"], ["menu"]], nav=False, key=None)
    if key in snow_court.NAMES:
        return await snow_court.show(inter, key, stamp, send=reply)
    expired = key.startswith("answer") and stamp != day.isoformat()
    if expired:
        key = PAGES.get(key, "game")
    async with bot.transaction() as db:
        notice = await w.act(db, g, u, key, day)
        goals = await w.targets(db, g)
        totals, mine = await w.progress(db, g, u)
        flakes, skin, frame, chest = (
            await w.rows(db, "SELECT flakes,skin,frame,chest FROM winter26_players WHERE g=? AND u=?", (g, u))
        )[0]
        owned = await s.inventory(db, g, u)
        gift = await w.rows(db, "SELECT recipient FROM winter26_gifts WHERE g=? AND u=?", (g, u))
        wrapped = await w.first(db, "SELECT keepsake FROM winter26_parcels WHERE g=? AND u=?", (g, u), "")
        received = await w.first(
            db,
            "SELECT item FROM snow_items WHERE g=? AND u=? AND item IN ('santa_rose','santa_chime','santa_book')",
            (g, u),
            "",
        )
        mar = await s.couple(db, g, u)
        pairdays = await w.pair_days(db, g, *mar) if mar else 0
        rings = bool(
            mar and await w.first(db, "SELECT COUNT(*)=2 FROM winter26_rings WHERE g=? AND u IN (?,?)", (g, *mar[:2]))
        )
        played = await w.first(db, "SELECT 1 FROM winter26_games WHERE g=? AND u=? AND day=?", (g, u, str(day)))
        used, _ = await s.basket(db, g, u, day)
        duel_won = await w.first(db, "SELECT 1 FROM snow_duel_rewards WHERE g=? AND u=? AND day=?", (g, u, str(day)))
    page = PAGES.get(key, key)
    banner = page
    lines, actions = [], []
    wins = sum(bool(n) and t >= goal for n, t, goal in zip(mine, totals, goals))
    if page == "ball":
        banner = "siege"
        if idx is None:
            lines = [
                "**Бал завершён.** Спасибо всем, кто держал оборону!",
                f"Двор победил **{sum(t >= goal for t, goal in zip(totals, goals))} из 4** боссов.",
                "Финальный сундук и знаки ждут в разделе «Мои награды».",
            ]
            actions = [["gifts", "dress", "archive", "wintertop"]]
        else:
            chapter = sum(f"shard{i}" in owned for i in range(4))
            snow_left = 5 if used < 0 else 5 - used
            until = w.DATES[idx].split("–")[-1].strip()
            lines = [
                f"## Неделя {idx + 1} из 4 · {w.BOSSES[idx]}",
                f"⚔ Урон двора · **{min(totals[idx], goals[idx])}/{goals[idx]}**"
                + (" · **победа!**" if totals[idx] >= goals[idx] else f" · бой идёт до {until}"),
                f"❄ Твои снежинки · **{flakes}** — тратятся в Лавке бала до 10 января",
                "",
                "**Сегодня** · обновится в полночь по Москве",
                ("✅" if snow_left == 0 else "▫️") + f" Осада — снежков осталось {snow_left}/5",
                ("✅" if played else "▫️") + " Загадка дня",
                ("✅" if played and snow_left == 0 else "▫️") + f" Бонус дня за осаду и загадку · +{w.DAILY_BONUS} ❄",
            ]
            if chapter < 4 and chapter <= idx:
                lines.append(f"▫️ Журнал Следопыта — глава {chapter + 1} ждёт разгадки")
            lines.append(("✅" if duel_won else "▫️") + f" Снежная дуэль — победа +{s.DUEL_REWARD} ❄")
            left = w.days_left(day)
            if left <= 3:
                lines.append(
                    f"\n⚠️ **До закрытия лавки {left} дн.** Непотраченные снежинки после 10 января сгорят."
                )
            lines.append("-# Впервые на балу? Нажми «Как играть».")
            actions = [
                ["wb:siege", "game", "wb:journal", "wb:duels"],
                ["wb:store", "dress", "gifts", "wintertop"],
                ["santa", "wb:princess", "pair", "wb:relay"],
                ["rules", "calendar", "archive", "menu"],
            ]
    elif page == "archive":
        banner = "victory" if totals[3] >= goals[3] else "archive"
        for i, name in enumerate(w.BOSSES):
            status = (
                "победа"
                if totals[i] >= goals[i]
                else "битва идёт"
                if idx == i
                else "впереди"
                if idx is not None and i > idx
                else "цель не достигнута"
            )
            lines.append(f"**{name}** · {w.DATES[i]} · {status} · {min(totals[i], goals[i])}/{goals[i]}")
        actions = [["wb:siege", "gifts"] if idx is not None else ["gifts"]]
    elif page == "santa":
        if day < w.REVEAL:
            lines = [
                "**Тайный Санта — бесплатный обмен подарками.**",
                "Выбери один из трёх значков: его получит случайный гость двора. "
                "А 1 января и тебе придёт подарок от кого-то другого — имя дарителя останется тайной.",
                "Запись открыта до 31 декабря включительно. Значок можно поставить на витрину профиля.",
                "",
            ]
            for name, _, wish in w.SANTA.values():
                lines.append(f"**{name}** — «{wish}»")
            if gift:
                lines.append(
                    f"\n✅ Ты в списке. Под ёлкой лежит **{w.SANTA.get(wrapped, w.SANTA['book'])[0]}** — "
                    "до 31 декабря выбор можно поменять."
                )
            actions = [["wb:wrap_" + item for item in w.SANTA]]
        elif received:
            name, _, wish = w.SANTA[received.removeprefix("santa_")]
            sender = "Принцессы" if gift and gift[0][0] == u else "Тайного Санты"
            lines = [
                f"**Тебе пришла посылка от {sender}!**",
                f"Внутри — **{name}**. В записке написано: «{wish}»",
                "Значок уже в коллекции. Выбери его на витрине профиля.",
            ]
            actions = [["showcase"]]
        else:
            lines = ["Камеристка вручила новогодние посылки. Запись на обмен закончилась 31 декабря."]
    elif page == "game":
        if idx is None:
            lines = ["Дух Метели принимает гостей с 15 декабря по 10 января."]
        else:
            question, answers, _ = w.PUZZLES[(day - w.START).days % len(w.PUZZLES)]
            lines = [
                f"**{question}**",
                f"Верный ответ — {w.RIDDLE_REWARD[0]} снежинок, неверный — {w.RIDDLE_REWARD[1]}. Одна попытка в день.",
            ]
            if played:
                lines.append("Следующая загадка откроется в полночь по Москве.")
            else:
                actions = [[btn(f"wb:answer{i}", a) for i, a in enumerate(answers)]]
    elif page == "pair":
        lines = [
            "**Кольца Зимней луны** — парные кольца в карточке пары. Получить их можно тремя путями:",
            "1. **Бесплатно** — здесь: в один и тот же день оба супруга выполняют свою часть. Нужно 3 таких дня.",
            f"2. В Лавке бала за **{s.SHOP['rings'][1]} ❄**.",
            f"3. За **{s.RINGS_DISCOUNT} ❄**, если пара пройдёт «Прикрой меня» — четыре хода по очереди.",
            "",
        ]
        if not mar:
            lines.append("Парное поручение доступно супругам. Сначала нужен брак при дворе — `/брак`.")
        elif rings:
            lines.append("💍 **Кольца Зимней луны уже у вашей пары.**")
        else:
            lines.append(f"**Совместные дни · {min(pairdays, 3)}/3**")
            if idx is not None:
                lines.append("Сегодняшнее поручение: " + PAIR_TASKS[(day - w.START).days % 3])
                actions = [["pairday"]]
        actions.append(["couple", "wb:relay", "wb:itemrings"] if mar else ["wb:itemrings"])
    elif page == "dress":
        banner = "shop"
        allowed = {
            "classic": True,
            "bare": True,
            "hall": sum(bool(n) for n in mine) >= 3,
            "frost": any(mine),
            "crown": wins == 4,
            **{k: k in owned for k in s.SHOP},
        }
        worn = {skin or "classic", frame or "bare"}

        def entry(k):
            mark = "✅" if allowed[k] else "🔒"
            tail = " · **надето**" if k in worn else ""
            return f"{mark} {snow_court.rarity_gem(k)} {ACTIONS[k][0]} — {LOOKS[k]}{tail}"

        lines = [
            f"Сейчас · карточка **{SKINS.get(skin, skin)}**, рамка **{FRAMES.get(frame, frame)}**",
            "-# " + " · ".join(snow_court.rarity_tag(r) for r in ("classic", "ballroom", "throne")),
            "",
            "**Фон карточки профиля**",
            *map(entry, SKIN_KEYS),
            "",
            "**Рамка аватара**",
            *map(entry, FRAME_KEYS),
            "-# Нажми на открытое оформление, чтобы надеть его.",
        ]
        actions = [
            [k for k in SKIN_KEYS if allowed[k] and k not in worn],
            [k for k in FRAME_KEYS if allowed[k] and k not in worn],
            ["profile", "wb:store"],
        ]
    elif page == "gifts":
        lines = [f"❄ **{flakes}** снежинок · недель осады с твоим участием **{sum(bool(n) for n in mine)}/4**", ""]
        for i, mark in enumerate(w.SIGILS):
            got = mine[i] and totals[i] >= goals[i]
            lines.append(("◆" if got else "◇") + f" {mark} · {w.BOSSES[i]}" + (" — получен" if got else ""))
        lines.append("-# Знак недели получают все, кто бросал снежки по боссу, если двор его победил.")
        lines.append(
            "\n**Финальный сундук** · 1 000 монет каждому, кто хоть раз бросал снежки. "
            "Откроется сразу после победы над Королевой Метели или 11 января."
        )
        actions = [["dress", "showcase", "wb:princess", "pair"]]
        if not chest and any(mine) and (day >= w.END or totals[3] >= goals[3]):
            actions.insert(0, ["claim"])
        if chest:
            lines.append("✅ Сундук получен.")
    if expired:
        notice = "Наступил новый день. Выбери действие на обновлённой странице."
    if notice:
        lines.insert(0, f"**{notice}**")
    if page != "ball":
        actions.append(["ball", "menu"])
    elif idx is None:
        actions.append(["menu"])
    rows = [
        [("wb:" + item if isinstance(item, str) and item in ACTIONS else item) for item in row]
        for row in actions
        if row
    ]
    for row in rows:
        for item in row:
            if isinstance(item, discord.ui.Button) and item.custom_id.startswith("sd:wb:answer"):
                item.custom_id += "@" + day.isoformat()
    await send_page(inter, lines, banner, rows)


@bot.tree.command(name="бал", description="Бал зимней луны — осада, загадки, подарки и оформление")
@discord.app_commands.guild_only()
async def ball(inter: discord.Interaction):
    await show(inter)

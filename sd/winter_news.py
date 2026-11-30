"""Объявления Бала зимней луны в канале бота и личные напоминания игрокам."""

import time
from datetime import datetime, timedelta

import discord

from . import winter_state as w
from .core import bot, bot_channel

COLOR = 0x9FBED9
REMIND_HOUR = 18

# Короткая сценка к победе над каждым противником (картинка — winter_art/defeat{i}.jpg, если есть).
VICTORY_SCENES = (
    "Щит Стража раскалывается по старой трещине. Рыцарь опускается на колено, снимает шлем — "
    "и впервые за всю осаду улыбается: *«Ворота ваши. Берегите огонь у входа»*.",
    "Волк больше не рычит. Он садится у колодца, долго смотрит на двор и уходит в лес. "
    "Наутро у ворот находят его следы: они не убегают, а провожают каждого гостя до самого бала.",
    "Сани Крампуса намертво вязнут в сугробе. Он ворчит, звенит бубенцами, а потом высыпает "
    "на снег горсть леденцов: *«Ладно уж. Пусть у этого двора будет праздник»*.",
    "Последнее зеркало трескается, и метель стихает на полуслове. Королева кладёт корону у ворот: "
    "*«Вы зажгли фонарь, который я гасила сто зим. Танцуйте — эта ночь ваша»*. Над площадью встаёт полная луна.",
)


def victory_art(i):
    """Имя арта для победы над i-м противником или None (тогда объявление без картинки)."""
    return w.art_or(f"defeat{i}", "victory" if i == 3 else None)
_last_news = 0.0
_last_scan = None


async def claim(key):
    """Отмечает объявление как отправленное. True — если его ещё не было."""
    async with bot.transaction() as db:
        cur = await db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (key, str(int(time.time()))))
    return cur.rowcount == 1


async def news_for(g, day):
    """Список (ключ, заголовок, текст) объявлений, которые пора опубликовать на сервере."""
    idx = w.stage(day)
    items = []
    if idx is not None:
        goals = await w.targets(bot.db, g)
        if idx == 0:
            items.append((
                "stage0",
                "🌙 Бал зимней луны открыт!",
                "До 10 января двор вместе осаждает четырёх зимних противников — по одному в неделю.\n"
                "Каждый день: 5 снежков, загадка дня и глава «Журнала Следопыта». "
                "Снежинки тратятся в лавке на рамки, фон профиля и кольца для пары.\n"
                f"Первый противник — **{w.BOSSES[0]}**. Открой **/бал** и нажми «Как играть».",
            ))
        else:
            items.append((
                f"stage{idx}",
                f"❄ Неделя {idx + 1} из 4 · {w.BOSSES[idx]}",
                f"На площадь вышел новый противник — **{w.BOSSES[idx]}** ({w.DATES[idx]}). "
                f"Цель двора — **{goals[idx]}** урона. Все, кто бросит хотя бы один снежок, "
                f"получат знак «{w.SIGILS[idx]}», если двор победит.\nОткрой **/бал → На осаду**.",
            ))
        totals = [0] * 4
        for boss, damage in await w.rows(
            bot.db, "SELECT boss,SUM(damage) FROM winter26_raids WHERE g=? GROUP BY boss", (g,)
        ):
            totals[boss] = damage or 0
        for i in range(idx + 1):
            if totals[i] >= goals[i]:
                items.append((
                    f"victory{i}",
                    f"🏆 Двор победил: {w.BOSSES[i]}",
                    f"{VICTORY_SCENES[i]}\n\n"
                    f"Набрано **{totals[i]}** урона из {goals[i]}. Все, кто бросал снежки на этой неделе, "
                    f"получили знак «{w.SIGILS[i]}»."
                    + (" Финальный сундук уже можно открыть в **/бал → Подарки**." if i == 3 else ""),
                ))
        if day >= w.REVEAL:
            items.append((
                "reveal",
                "🎁 Подарки под ёлкой",
                "Тайный Санта разнёс посылки, а Принцесса ждёт гостей с подарком: 250 монет и 25 снежинок.\n"
                "Забери его до 10 января в **/бал → Дар Принцессы**.",
            ))
        if w.days_left(day) <= 3:
            items.append((
                "lastcall",
                "⏳ Последние дни бала",
                "Бал завершится после **10 января**. Непотраченные снежинки сгорят — "
                "загляни в **/бал → Лавка бала**, пока она открыта.",
            ))
    elif w.END <= day < w.END + timedelta(days=3):
        items.append((
            "end",
            "🌙 Бал зимней луны завершён",
            "Спасибо всем, кто был на площади! Знаки, оформление и кольца остались в профилях.\n"
            "Участники осады могут открыть финальный сундук в **/бал → Подарки**, итоги — в «Зимнем топе».",
        ))
    return items


async def post_news():
    """Раз в пять минут проверяет, не пора ли объявить этап бала."""
    global _last_news
    day = w.today()
    if not w.START <= day < w.END + timedelta(days=3) or time.monotonic() - _last_news < 300:
        return
    _last_news = time.monotonic()
    for guild in bot.guilds:
        channel = bot_channel(guild)
        if channel is None:
            continue
        for key, title, text in await news_for(guild.id, day):
            if not await claim(f"winter26_news_{guild.id}_{key}"):
                continue
            embed = discord.Embed(title=title, description=text, color=COLOR)
            extra = {}
            art = victory_art(int(key[7:])) if key.startswith("victory") else None
            if art:
                embed.set_image(url=f"attachment://{art}.jpg")
                extra["file"] = discord.File(w.ART / f"{art}.jpg", filename=f"{art}.jpg")
            try:
                await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none(), **extra)
            except discord.HTTPException as ex:
                print("Не отправлено объявление бала:", guild.id, key, repr(ex))


async def todo(db, g, u, day):
    """Что игрок ещё не сделал сегодня: список коротких пунктов."""
    used = await w.first(db, "SELECT used FROM snow_baskets WHERE g=? AND u=? AND day=?", (g, u, str(day)), -1)
    left = 5 if used < 0 else max(0, 5 - used)
    items = []
    if left:
        items.append(f"снежки ({left} из 5)")
    if not await w.first(db, "SELECT 1 FROM winter26_games WHERE g=? AND u=? AND day=?", (g, u, str(day))):
        items.append("загадка дня")
    return items


async def send_reminders():
    """После 18:00 по Москве — одно личное напоминание в день тем, кто его включил."""
    global _last_scan
    now = datetime.now(w.COURT_TZ)
    day = now.date()
    if w.stage(day) is None or now.hour < REMIND_HOUR:
        return
    hour = now.strftime("%Y%m%d%H")
    if _last_scan == hour:
        return
    _last_scan = hour
    recipients = await w.rows(
        bot.db, "SELECT g,u FROM winter26_reminders WHERE enabled=1 AND last_day IS NOT ?", (str(day),)
    )
    for g, u in recipients:
        guild = bot.get_guild(g)
        member = guild.get_member(u) if guild else None
        if member is None:
            continue
        async with bot.transaction() as db:
            items = await todo(db, g, u, day)
            if not items:
                continue
            changed = await db.execute(
                "UPDATE winter26_reminders SET last_day=? WHERE g=? AND u=? AND enabled=1 AND last_day IS NOT ?",
                (str(day), g, u, str(day)),
            )
        if changed.rowcount != 1:
            continue
        text = (
            f"**{discord.utils.escape_markdown(guild.name)} · Бал зимней луны**\n"
            f"Сегодня ещё ждут: {', '.join(items)}. Новый день начнётся в полночь по Москве — открой **/бал**."
        )
        if w.days_left(day) <= 3:
            text += "\nБал скоро закончится: потрать снежинки в лавке до конца 10 января."
        text += "\n-# Выключить: /бал → «Как играть» → «Выключить напоминания»."
        try:
            await member.send(text, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as ex:
            print("Не отправлено напоминание бала:", g, u, repr(ex))

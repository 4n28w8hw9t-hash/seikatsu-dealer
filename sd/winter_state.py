"""Бал зимней луны 2026/27. Все изменения проходят в одной транзакции бота."""

from datetime import date, datetime, time, timedelta
from pathlib import Path
from random import SystemRandom

from .core import bot
from .ledger import record
from .quests import COURT_TZ

START, REVEAL, END = date(2026, 12, 15), date(2027, 1, 1), date(2027, 1, 11)
BOSSES = ("Ледяной Страж", "Лунный Волк", "Крампус", "Королева Метели")
DATES = ("15–21 декабря", "22–28 декабря", "29 декабря – 4 января", "5–10 января")
GOALS = (60, 80, 100, 120)
SIGILS = ("Печать Стража", "Лунный след", "Бубенец Крампуса", "Корона Метели")
ART = Path(__file__).resolve().parents[1] / "winter_art"


def art_or(key, fallback):
    """Необязательный арт сюжета (winter_art/<key>.jpg); если его ещё не положили — запасной."""
    return key if (ART / f"{key}.jpg").exists() else fallback
# Награды за загадку дня: верный и неверный ответ. Бонус дня — за пустую корзинку и загадку.
# Расчёт: даже без единого попадания и с неверными ответами за 27 дней бала выходит
# 27 × (25 + 10 + 10) + 40 (журнал) + 25 (Принцесса) = 1280 ❄ — хватает на всё оформление лавки.
RIDDLE_REWARD = (20, 10)
DAILY_BONUS = 10
# Оформление профиля по редкости: обычное — фон и цвет карточки, эпическое — фон на всю
# карточку и эффекты, легендарное — меняет всю карточку вместе с рамками.
SKIN_LOOKS = ("classic", "hall", "night", "yard", "ballroom", "throne")
FRAME_LOOKS = ("bare", "frost", "crown", "lace", "aurora")
RARITY = {
    "common": ("Обычный", "gem_common", "⚪"),
    "epic": ("Эпический", "gem_epic", "🟣"),
    "legendary": ("Легендарный", "gem_legendary", "🟠"),
}
LOOK_RARITY = {"ballroom": "epic", "crown": "epic", "aurora": "epic", "throne": "legendary"}


def rarity(key):
    return RARITY[LOOK_RARITY.get(key, "common")]
SCHEMA = """
CREATE TABLE IF NOT EXISTS winter26_goals (g INTEGER,boss INTEGER,goal INTEGER, PRIMARY KEY(g,boss));
CREATE TABLE IF NOT EXISTS winter26_players (
 g INTEGER, u INTEGER, flakes INTEGER NOT NULL DEFAULT 0, night INTEGER DEFAULT 0,
 skin TEXT DEFAULT '', frame TEXT DEFAULT '', chest INTEGER DEFAULT 0, PRIMARY KEY(g,u));
CREATE TABLE IF NOT EXISTS winter26_raids (
 g INTEGER,u INTEGER,day TEXT,boss INTEGER,damage INTEGER, PRIMARY KEY(g,u,day));
CREATE INDEX IF NOT EXISTS winter26_boss ON winter26_raids(g,boss,u);
CREATE TABLE IF NOT EXISTS winter26_games (g INTEGER,u INTEGER,day TEXT, PRIMARY KEY(g,u,day));
CREATE TABLE IF NOT EXISTS winter26_pairs (
 g INTEGER,a INTEGER,b INTEGER,since INTEGER,day TEXT,u INTEGER, PRIMARY KEY(g,a,b,since,day,u));
CREATE TABLE IF NOT EXISTS winter26_rings (g INTEGER,u INTEGER, PRIMARY KEY(g,u));
CREATE TABLE IF NOT EXISTS winter26_gifts (g INTEGER,u INTEGER,recipient INTEGER, PRIMARY KEY(g,u));
"""


SANTA = {
    "rose": ("Роза под снегом", "wb_snow_rose", "Пусть даже в стужу рядом будет тот, кто согреет."),
    "chime": ("Бубенец бала", "wb_ball_chime", "Пусть новый год принесёт вести, от которых хочется танцевать."),
    "book": ("Книга пожеланий", "wb_wish_book", "Пусть самая смелая мечта найдёт место в твоей летописи."),
}
SCHEMA += """
CREATE TABLE IF NOT EXISTS winter26_parcels (g INTEGER,u INTEGER,keepsake TEXT NOT NULL,prepaid INTEGER NOT NULL,PRIMARY KEY(g,u));
CREATE TABLE IF NOT EXISTS winter26_engraving(g INTEGER,a INTEGER,b INTEGER,since INTEGER,PRIMARY KEY(g,a,b,since));
CREATE TABLE IF NOT EXISTS snow_baskets(g INTEGER,u INTEGER,day TEXT,used INTEGER DEFAULT 0,last_target INTEGER DEFAULT -1,PRIMARY KEY(g,u,day));
CREATE TABLE IF NOT EXISTS snow_forts(g INTEGER,boss INTEGER,hits INTEGER DEFAULT 0,shooter INTEGER DEFAULT 0,mirrors INTEGER DEFAULT 0,volley INTEGER DEFAULT 0,PRIMARY KEY(g,boss));
CREATE TABLE IF NOT EXISTS snow_items(g INTEGER,u INTEGER,item TEXT,PRIMARY KEY(g,u,item));
CREATE TABLE IF NOT EXISTS snow_pairs(g INTEGER,a INTEGER,b INTEGER,since INTEGER,step INTEGER DEFAULT 0,PRIMARY KEY(g,a,b,since));
CREATE TABLE IF NOT EXISTS snow_duels(id INTEGER PRIMARY KEY,g INTEGER,a INTEGER,b INTEGER,phase TEXT,round INTEGER DEFAULT 1,ma INTEGER DEFAULT -1,mb INTEGER DEFAULT -1,sa INTEGER DEFAULT 0,sb INTEGER DEFAULT 0,report TEXT DEFAULT '',expires INTEGER);
CREATE INDEX IF NOT EXISTS snow_duel_guild ON snow_duels(g,phase,expires);
CREATE TABLE IF NOT EXISTS snow_duel_rewards(g INTEGER,u INTEGER,day TEXT,PRIMARY KEY(g,u,day));
CREATE TABLE IF NOT EXISTS winter26_reminders(g INTEGER,u INTEGER,enabled INTEGER DEFAULT 1,last_day TEXT DEFAULT '',PRIMARY KEY(g,u));
"""
LAST_DAY = END - timedelta(days=1)


def today():
    return datetime.now(COURT_TZ).date()


def days_left(day):
    """Сколько дней бала осталось, включая сегодняшний."""
    return (END - day).days


def calendar_lines(day):
    """Общий календарь бала; текущий пункт отмечен стрелкой."""
    idx = stage(day)
    events = [
        (
            idx == i,
            f"**{DATES[i]}** · {i + 1}-я неделя осады — {BOSSES[i]}",
        )
        for i in range(4)
    ]
    events += [
        (START <= day < REVEAL, "**15–31 декабря** · запись на Тайного Санту (бесплатно)"),
        (
            REVEAL <= day < END,
            "**1–10 января** · посылки Тайного Санты и Дар Принцессы",
        ),
        (
            day == LAST_DAY,
            "**10 января** · последний день: лавка закрывается, снежинки сгорают",
        ),
        (
            day >= END,
            "**С 11 января** · финальный сундук для участников осады "
            "(откроется раньше, если двор победит Королеву)",
        ),
    ]
    return [("▸ " if now else "◦ ") + text for now, text in events]


def stage(day):
    return (day - START).days // 7 if START <= day < END else None


async def rows(db, query, args):
    async with db.execute(query, args) as cur:
        return await cur.fetchall()


async def first(db, query, args, default=0):
    result = await rows(db, query, args)
    return result[0][0] if result else default


async def targets(db, g):
    goals = list(GOALS)
    for boss, goal in await rows(db, "SELECT boss,goal FROM winter26_goals WHERE g=?", (g,)):
        goals[boss] = goal
    return goals


async def open_chapter(db, g, idx):
    if await first(db, "SELECT 1 FROM winter26_goals WHERE g=? AND boss=?", (g, idx)):
        return
    start_day = START + timedelta(days=7 * idx)
    since = int(datetime.combine(start_day - timedelta(days=14), time.min, COURT_TZ).timestamp())
    until = int(datetime.combine(start_day, time.min, COURT_TZ).timestamp())
    active = await first(
        db,
        "SELECT COUNT(*) FROM users WHERE guild_id=? AND "
        "((last_daily>=? AND last_daily<?) OR (last_work>=? AND last_work<?))",
        (g, since, until, since, until),
    )
    goal = max(GOALS[idx], active * 3 * (10 + 5 * idx))
    await db.execute("INSERT OR IGNORE INTO winter26_goals VALUES(?,?,?)", (g, idx, goal))


async def progress(db, g, u):
    result = await rows(
        db,
        "SELECT boss,SUM(damage),SUM(CASE WHEN u=? THEN 1 ELSE 0 END) "
        "FROM winter26_raids WHERE g=? GROUP BY boss",
        (u, g),
    )
    totals, mine = [0] * 4, [0] * 4
    for idx, damage, count in result:
        totals[idx], mine[idx] = damage, count
    return totals, mine


async def day_bonus(db, g, u, day):
    """Бонус за все дела дня. Вызывается из последнего из двух дел — броска и загадки, поэтому раз в день."""
    basket = await first(db, "SELECT used FROM snow_baskets WHERE g=? AND u=? AND day=?", (g, u, str(day)), -1)
    riddle = await first(db, "SELECT 1 FROM winter26_games WHERE g=? AND u=? AND day=?", (g, u, str(day)))
    if basket < 5 or not riddle:
        return ""
    await db.execute("UPDATE winter26_players SET flakes=flakes+? WHERE g=? AND u=?", (DAILY_BONUS, g, u))
    return f" Все дела дня выполнены — ещё +{DAILY_BONUS} снежинок."


async def cosmetics(db, g, u):
    result = await rows(db, "SELECT skin,frame FROM winter26_players WHERE g=? AND u=?", (g, u))
    return result[0] if result else ("", "")


async def pair_days(db, g, a, b, since):
    return await first(
        db,
        "SELECT COUNT(*) FROM (SELECT day FROM winter26_pairs WHERE "
        "g=? AND a=? AND b=? AND since=? GROUP BY day HAVING COUNT(*)=2)",
        (g, a, b, since),
    )


async def coin(db, g, u, amount, detail):
    await bot.ensure_user(db, g, u)
    await db.execute("UPDATE users SET balance=balance+? WHERE guild_id=? AND user_id=?", (amount, g, u))
    await record(db, g, u, amount, "winter", detail)


async def settle(db, g, day):
    if day < REVEAL:
        return
    entrants = [
        r[0] for r in await rows(db, "SELECT u FROM winter26_gifts WHERE g=? AND recipient IS NULL", (g,))
    ]
    SystemRandom().shuffle(entrants)
    for i, sender in enumerate(entrants):
        receiver = entrants[(i + 1) % len(entrants)]
        await db.execute("UPDATE winter26_gifts SET recipient=? WHERE g=? AND u=?", (receiver, g, sender))
        parcel = await rows(db, "SELECT keepsake,prepaid FROM winter26_parcels WHERE g=? AND u=?", (g,sender))
        keepsake,prepaid = parcel[0] if parcel else ("book",1)
        if prepaid:
            await coin(db,g,sender,500,"Возврат прежнего взноса Тайного Санты")
            await db.execute("UPDATE winter26_players SET flakes=flakes+50 WHERE g=? AND u=?", (g,sender))
        # При единственном госте подарок выбирает Принцесса.
        if sender == receiver:
            keepsake = SystemRandom().choice([key for key in SANTA if key!=keepsake])
        await db.execute("INSERT OR IGNORE INTO snow_items VALUES(?,?,?)",(g,receiver,"santa_"+keepsake))


async def deliver_gifts():
    day = today()
    if day < REVEAL:
        return
    guilds = await rows(bot.db, "SELECT DISTINCT g FROM winter26_gifts WHERE recipient IS NULL", ())
    for (g,) in guilds:
        async with bot.transaction() as db:
            await settle(db, g, day)


async def act(db, g, u, key, day):
    await db.execute("INSERT OR IGNORE INTO winter26_players(g,u) VALUES(?,?)", (g, u))
    await settle(db, g, day)
    idx = stage(day)
    if idx is not None:
        await open_chapter(db, g, idx)
    goals = await targets(db, g)
    totals, mine = await progress(db, g, u)
    wins = sum(bool(n) and t >= goal for n, t, goal in zip(mine, totals, goals))
    active_only = key in ("offer", "pairday") or key.startswith("answer")
    if active_only and idx is None:
        return "Бал проходит с 15 декабря по 10 января по Москве."
    if key.startswith("answer"):
        cur = await db.execute("INSERT OR IGNORE INTO winter26_games VALUES(?,?,?)", (g, u, str(day)))
        if not cur.rowcount:
            return "Сегодняшняя загадка уже разгадана. Новая — в полночь по Москве."
        correct = key == "answer" + str(PUZZLES[(day - START).days % len(PUZZLES)][2])
        reward = RIDDLE_REWARD[0] if correct else RIDDLE_REWARD[1]
        await db.execute("UPDATE winter26_players SET flakes=flakes+? WHERE g=? AND u=?", (reward, g, u))
        return (
            ("Верно!" if correct else "Дух Метели дарит утешительный приз.")
            + f" +{reward} снежинок."
            + await day_bonus(db, g, u, day)
        )
    if key.startswith("wrap_") and key[5:] in SANTA:
        if not START <= day < REVEAL:
            return "Камеристка принимает посылки с 15 по 31 декабря."
        item=key[5:]
        existing=await first(db,"SELECT 1 FROM winter26_gifts WHERE g=? AND u=?",(g,u))
        await db.execute("INSERT OR IGNORE INTO winter26_gifts(g,u) VALUES(?,?)",(g,u))
        await db.execute("INSERT INTO winter26_parcels VALUES(?,?,?,?) ON CONFLICT(g,u) DO UPDATE SET keepsake=excluded.keepsake",
                         (g,u,item,existing))
        return f"Камеристка запечатала подарок «{SANTA[item][0]}»."
    if key == "pairday":
        mar = await rows(db, "SELECT a,b,since FROM marriages WHERE guild_id=? AND (a=? OR b=?)", (g, u, u))
        if not mar:
            return "Для парного поручения нужен брак при дворе."
        a, b, since = mar[0]
        await db.execute(
            "INSERT OR IGNORE INTO winter26_pairs VALUES(?,?,?,?,?,?)", (g, a, b, since, str(day), u)
        )
        days = await pair_days(db, g, a, b, since)
        if days >= 3:
            await db.executemany("INSERT OR IGNORE INTO winter26_rings VALUES(?,?)", [(g, a), (g, b)])
            return "Кольца Зимней луны украшают ваш парный профиль."
        return f"Твоя часть поручения выполнена. Совместных дней {days}/3."
    if key in SKIN_LOOKS + FRAME_LOOKS:
        from .snowballs import SHOP, inventory

        owned = await inventory(db, g, u)
        allowed = {
            "hall": sum(bool(n) for n in mine) >= 3,
            "classic": True,
            "frost": any(mine),
            "crown": wins == 4,
            "bare": True,
            **{k: k in owned for k in SHOP},
        }
        if not allowed.get(key):
            return "Это оформление пока закрыто — условие указано в списке."
        column = "skin" if key in SKIN_LOOKS else "frame"
        await db.execute(
            f"UPDATE winter26_players SET {column}=? WHERE g=? AND u=?",
            ("" if key in ("classic", "bare") else key, g, u),
        )
        return "Оформление профиля сохранено."
    if key == "claim":
        if day < END and totals[3] < goals[3]:
            return "Сундук откроется после победы над Королевой или по окончании бала."
        if not any(mine):
            return "Сундук получают те, кто хотя бы раз бросал снежки в осаде."
        cur = await db.execute("UPDATE winter26_players SET chest=1 WHERE g=? AND u=? AND chest=0", (g, u))
        if not cur.rowcount:
            return "Финальный сундук уже открыт."
        await coin(db, g, u, 1000, "Сундук Зимней луны")
        return "В сундуке 1 000 монет. Казначей зачислил их на баланс."
    return ""


PUZZLES = (
    ("На гербе ночи два рога, а в небе он один. Что это?", ("Месяц", "Олень", "Фонарь"), 0),
    ("Звенит на санях Крампуса, хотя у него нет голоса.", ("Снежинка", "Бубенец", "Ключ"), 1),
    ("Кто рисует на стекле серебром до рассвета?", ("Герольд", "Лунный Волк", "Мороз"), 2),
    ("Шесть лучей, ни одного огня. Что лежит на рукаве?", ("Снежинка", "Корона", "Звезда"), 0),
    ("У кого в лавке фонарь, сундук и сдача снежинками?", ("Хранитель", "Герольд", "Рыцарь"), 0),
    ("Кто держит список гостей и читает указы?", ("Камеристка", "Герольд", "Караульный"), 1),
    ("Пришёл без ног, завыл без горла, замёл следы во дворе.", ("Гонец", "Ворон", "Ветер"), 2),
    ("Сплю под снегом, весной звеню, летом бегу. Кто я?", ("Ручей", "Ветка", "Бубенец"), 0),
    ("Сколько острых концов у полумесяца на знамени?", ("Один", "Два", "Четыре"), 1),
    ("Что оставит Волк на снегу, перепрыгнув через ров?", ("Иней", "Печать", "След лапы"), 2),
    ("Какой узор у Духа Метели на шутовском камзоле?", ("Ромбы", "Полосы", "Розы"), 0),
    ("Кто хранит подарок и прикладывает палец к губам?", ("Принцесса", "Камеристка", "Герольд"), 1),
    ("Висит под крышей прозрачный клинок. Из чего он?", ("Хрусталь", "Стекло", "Лёд"), 2),
    ("Кто оставляет следы лап у ворот во второй главе бала?", ("Волк", "Олень", "Лис"), 0),
    ("Что отгоняет туман и не оставляет следа на снегу?", ("Цепь", "Свет фонаря", "Копыто"), 1),
    ("Какой металл дал имя венцу за четыре победы?", ("Медь", "Золото", "Серебро"), 2),
    ("Кого слышно по звону бубенцов ещё до его появления?", ("Крампуса", "Стража", "Королеву"), 0),
    ("К какому часу двор ждёт новую загадку по Москве?", ("К рассвету", "К полуночи", "К полудню"), 1),
    ("В какой день Камеристка раскрывает подарки?", ("31 декабря", "7 января", "1 января"), 2),
    (
        "Что остаётся у двух супругов после трёх совместных дней?",
        ("Парные кольца", "Один ключ", "Один венец"),
        0,
    ),
    ("Как называется карточка за три главы битв?", ("Иней", "Лунный зал", "Зимний караул"), 1),
    ("Какой предмет носит ледяной Страж для защиты?", ("Веер", "Бубенец", "Щит"), 2),
    ("Что разливается над тундрой зелёной лентой света?", ("Сияние", "Метель", "Туман"), 0),
    ("Какая рамка ждёт за первый выход в дозор?", ("Венец", "Иней", "Месяц"), 1),
    ("Кто поведёт последнюю метель к воротам дворца?", ("Лунный Волк", "Герольд", "Королева Метели"), 2),
    ("Что питает корону Королевы во второй боевой стойке?", ("Зеркало", "Бубенец", "Фонарь"), 0),
    ("Какой подарок под ёлкой скрывает имя дарителя?", ("Сундук двора", "Тайный Санта", "Парное кольцо"), 1),
)

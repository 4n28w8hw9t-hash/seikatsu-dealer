"""Достижения: редкость, прогресс и награда монетами за открытие."""
import discord
from discord import app_commands

from .core import E, AFTER_ACTION, bot, embed, fmt, iconize, send_card
from .ledger import record as ledger_record
from .levels import level_of

# редкость: (название, значок, награда в монетах)
RARITY = {
    "common": ("Обычное", "⚪", 200),
    "rare": ("Редкое", "🔵", 500),
    "epic": ("Эпическое", "🟣", 1500),
    "legendary": ("Легендарное", "🟠", 5000),
}
# (ключ, название, условие, редкость, показатель, сколько нужно)
ACHIEVEMENTS = [
    ("first", "Первое слово", "написать первое сообщение", "common", "msgs", 1),
    ("work1", "Первая служба", "выйти на службу (/служба)", "common", "works", 1),
    ("voice10", "Голос двора", "10 часов в голосовых", "common", "voice", 600),
    ("lvl10", "Первая ступень", "достичь 10 уровня", "common", "level", 10),
    ("lucky", "Везунчик", "10 побед в монетке", "common", "flips", 10),
    ("duelist", "Дуэлянт", "первая победа в дуэли", "common", "duels", 1),
    ("chatter", "Болтун", "1 000 сообщений", "rare", "msgs", 1000),
    ("daily7", "Завсегдатай", "забирать награду 7 дней подряд", "rare", "streak", 7),
    ("rich", "Тугой кошелёк", "иметь 10 000 монет", "rare", "coins", 10000),
    ("married", "Узы", "вступить в брак", "rare", "married", 1),
    ("creator", "Творец", "создать свою роль", "rare", "created", 1),
    ("voice100", "Живёт в войсе", "100 часов в голосовых", "epic", "voice", 6000),
    ("lvl50", "Полпути к трону", "достичь 50 уровня", "epic", "level", 50),
    ("daily30", "Верный двору", "забирать награду 30 дней подряд", "epic", "streak", 30),
    ("champion", "Чемпион арены", "25 побед в дуэлях", "epic", "duels", 25),
    ("designer", "Модельер", "продать свои роли 10 раз", "epic", "sold", 10),
    ("lvl100", "Вершина", "достичь 100 уровня — высший титул пути", "legendary", "level", 100),
    ("treasurer", "Казначей", "иметь 100 000 монет", "legendary", "coins", 100000),
    ("trendsetter", "Законодатель моды", "одну твою роль купили 25 человек", "legendary", "best", 25),
    ("icon", "Икона стиля", "самая продаваемая роль на сервере (от 5 продаж)", "legendary", "top", 1),
]
COLLECTION_KEY = "complete"
ACHIEVEMENTS.extend([
    ("pair10", "Два сердца", "достичь 10-го уровня брака", "rare", "pair_level", 10),
    ("pair25", "Крепкий союз", "достичь 25-го уровня брака", "epic", "pair_level", 25),
    ("pair50", "Союз корон", "достичь 50-го уровня брака", "legendary", "pair_level", 50),
    ("season3", "В числе лучших", "закончить месяц в тройке лидеров по опыту", "epic", "season_top", 1),
    ("season1", "Первый при дворе", "занять первое место в месячном топе по опыту", "legendary", "season_first", 1),
    ("quests1", "Долг исполнен", "забрать награду за три недельных поручения", "rare", "weekly_claimed", 1),
])
COLLECTION_KEYS = frozenset(key for key, *_ in ACHIEVEMENTS)
ACHIEVEMENTS.append((COLLECTION_KEY, "Полная коллекция", "открыть все остальные достижения",
                     "legendary", "collection", len(COLLECTION_KEYS)))
BY_KEY = {a[0]: a for a in ACHIEVEMENTS}
# объявления о достижениях пингуют игроков (но никогда @everyone и роли)
PING_PLAYERS = discord.AllowedMentions(everyone=False, users=True, roles=False, replied_user=False)


async def get_stats(guild_id: int, user_id: int) -> dict:
    u = await bot.get_user(guild_id, user_id)
    cur = await bot.db.execute(
        "SELECT xp,msgs,voice_min,duel_wins,flip_wins,works,ach FROM users "
        "WHERE guild_id=? AND user_id=?", (guild_id, user_id))
    xp, msgs, vmin, duels, flips, works, ach = await cur.fetchone()
    from .market import role_stats
    from .marriage import get_marriage
    mar = await get_marriage(guild_id, user_id)
    roles = await role_stats(guild_id, user_id)
    async with bot.db.execute(
        "SELECT (SELECT MIN(place) FROM season_awards WHERE guild_id=? AND user_id=?), "
        "EXISTS (SELECT 1 FROM weekly_quests WHERE guild_id=? AND user_id=? AND claimed=1)",
        (guild_id, user_id, guild_id, user_id),
    ) as cur:
        season_place, weekly_claimed = await cur.fetchone()
    unlocked = set(filter(None, (ach or "").split(",")))
    return {"xp": xp or 0, "level": level_of(xp or 0), "msgs": msgs or 0, "voice": vmin or 0,
            "duels": duels or 0, "flips": flips or 0, "works": works or 0,
            "coins": u["balance"], "streak": u["streak"], "married": int(mar is not None),
            "marriage": mar, "created": roles["created"], "sold": roles["sold"],
            "best": roles["best"], "top": int(roles["top"]),
            "pair_level": level_of(mar["xp"] or 0) if mar else 0,
            "season_top": int(season_place in (1, 2, 3)),
            "season_first": int(season_place == 1),
            "weekly_claimed": weekly_claimed,
            "collection": len(unlocked & COLLECTION_KEYS),
            "ach": unlocked}


async def unlock(guild_id: int, user_id: int) -> list[str]:
    """Открывает заработанные достижения и выдаёт за них монеты. Возвращает новые."""
    s = await get_stats(guild_id, user_id)
    new = [k for k, _, _, _, stat, need in ACHIEVEMENTS
           if k != COLLECTION_KEY and k not in s["ach"] and s[stat] >= need]
    collection_due = COLLECTION_KEY not in s["ach"] and COLLECTION_KEYS.issubset(s["ach"].union(new))
    if not new and not collection_due:
        return []
    async with bot.transaction() as db:
        async with db.execute("SELECT ach FROM users WHERE guild_id=? AND user_id=?",
                              (guild_id, user_id)) as cur:
            row = await cur.fetchone()
        if row is None:
            return []
        unlocked = set(filter(None, (row[0] or "").split(",")))
        new = [key for key in new if key not in unlocked]
        if COLLECTION_KEY not in unlocked and COLLECTION_KEYS.issubset(unlocked.union(new)):
            new.append(COLLECTION_KEY)
        if not new:
            return []
        reward = sum(RARITY[BY_KEY[key][3]][2] for key in new)
        await db.execute(
            "UPDATE users SET ach=?, balance=balance+? WHERE guild_id=? AND user_id=?",
            (",".join(sorted(unlocked.union(new))), reward, guild_id, user_id))
        await ledger_record(db, guild_id, user_id, reward, "achievement",
                            ", ".join(BY_KEY[key][1] for key in new))
    return new


async def unlock_pair(guild_id: int, user_id: int):
    """unlock игрока; если открылось брачное достижение — сразу и у супруга (уровень брака общий).

    Возвращает (новые игрока, id супруга или None, новые супруга)."""
    new = await unlock(guild_id, user_id)
    if not any(key in MARRIAGE_ACHIEVEMENTS for key in new):
        return new, None, []
    from .marriage import get_marriage, other_of
    mar = await get_marriage(guild_id, user_id)
    if not mar:
        return new, None, []
    partner = other_of(mar, user_id)
    return new, partner, await unlock(guild_id, partner)


def pair_announce(user_id: int, new: list[str], partner: int | None, partner_new: list[str]) -> str:
    """Объявление: общие достижения пары — одной строкой на обоих, остальное — каждому своё."""
    def head(who, verb, keys):
        noun = "достижение" if len(keys) == 1 else "достижения"
        return f"🏅 {who} {verb} {noun}!\n{unlocked_text(keys)}"
    shared = [key for key in new if key in partner_new]
    own = [key for key in new if key not in shared]
    rest = [key for key in partner_new if key not in shared]
    parts = []
    if shared:
        parts.append(head(f"<@{user_id}> и <@{partner}>", "открывают", shared))
    if own:
        parts.append(head(f"<@{user_id}>", "открывает", own))
    if rest:
        parts.append(head(f"<@{partner}>", "открывает", rest))
    return "\n\n".join(parts)


def unlocked_text(new: list[str]) -> str:
    lines = []
    for k in new:
        _, name, cond, rar, _, _ = BY_KEY[k]
        rname, icon, reward = RARITY[rar]
        lines.append(f"{E(f'sd_ach_{k}', icon)} **{name}** · {rname} — {cond}\n"
                     f"Награда: +**{fmt(reward)}**")
    return "\n\n".join(lines)


async def notify(inter: discord.Interaction):
    """После каждой команды и кнопки: проверить достижения игрока и сообщить о новых."""
    if not inter.guild_id or not inter.response.is_done():
        return
    new, partner, partner_new = await unlock_pair(inter.guild_id, inter.user.id)
    if partner_new:   # открыли вдвоём — объявляем и пингуем обоих
        who = [inter.user.id] * bool(new) + [partner]
        content = "🏅 " + " и ".join(f"<@{uid}>" for uid in who) + (
            " открывают достижение!" if len(who) > 1 else " открывает достижение!")
        e = embed("🏅 Достижение пары", pair_announce(inter.user.id, new, partner, partner_new),
                  discord.Color.gold())
    elif new:
        content = f"🏅 {inter.user.mention} открывает {'достижение' if len(new) == 1 else 'достижения'}!"
        e = embed("🏅 Новое достижение" if len(new) == 1 else "🏅 Новые достижения",
                  unlocked_text(new), discord.Color.gold())
    else:
        return
    try:
        await inter.followup.send(iconize(content), embed=e, allowed_mentions=PING_PLAYERS)
    except discord.HTTPException:
        pass

AFTER_ACTION.append(notify)


MARRIAGE_ACHIEVEMENTS = ("married", "pair10", "pair25", "pair50")


def achievement_line(entry, stats):
    key, label, condition, _, stat, needed = entry
    if key in stats["ach"]:
        return f"{E(f'sd_ach_{key}', '🏅')} **{label}** — {condition}"
    have = min(stats[stat], needed)
    unit = ""
    if stat == "voice":
        have, needed, unit = have // 60, needed // 60, " ч"
    progress = f" ({have:,}/{needed:,}{unit})".replace(",", " ") if needed > 1 else ""
    return f"{E(f'sd_ach_{key}_off', '🔒')} {label} — {condition}{progress}"


async def show_achievements(inter, member, *, marriage_only=False):
    await unlock(inter.guild_id, member.id)
    stats = await get_stats(inter.guild_id, member.id)
    opened = stats["ach"] & BY_KEY.keys()
    count = sum(key in opened for key in MARRIAGE_ACHIEVEMENTS)
    marriage_title = f"{E('sd_marriage_ach', '💍')} Достижения брака · {count}/{len(MARRIAGE_ACHIEVEMENTS)}"
    marriage_lines = []
    for key in MARRIAGE_ACHIEVEMENTS:
        entry = BY_KEY[key]
        reward = RARITY[entry[3]][2]
        marriage_lines.append(f"{achievement_line(entry, stats)} · +{reward:,} монет".replace(",", " "))
    marriage_text = "\n".join(marriage_lines)
    if marriage_only:
        card = embed(marriage_title, marriage_text)
        return await send_card(inter, card, "marry", rows=[["couple", "ach"]])

    card = embed(f"Достижения {member.display_name} · {len(opened)}/{len(ACHIEVEMENTS)}",
                 "🏅 открыто · 🔒 закрыто · награда выдаётся сразу при открытии")
    for rarity, (name, icon, reward) in RARITY.items():
        lines = [achievement_line(entry, stats) for entry in ACHIEVEMENTS
                 if entry[3] == rarity and entry[0] not in MARRIAGE_ACHIEVEMENTS]
        header = f"{E(f'sd_gem_{rarity}', icon)} {name} · +{reward:,} монет".replace(",", " ")
        card.add_field(name=header, value="\n".join(lines), inline=False)
    card.add_field(name=marriage_title, value=marriage_text, inline=False)
    await send_card(inter, card, "top", rows=[["profile"]])


@bot.tree.command(name="достижения", description="Достижения, прогресс и награды")
@app_commands.guild_only()
@app_commands.describe(участник="Чьи достижения посмотреть")
async def achievements(inter: discord.Interaction, участник: discord.Member | None = None):
    await show_achievements(inter, участник or inter.user)

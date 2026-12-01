"""Релиз: полный вайп базы игроков, чистый канал команд с памяткой и посты в «Вести двора».

/эко релиз            — показать, что будет сделано (ничего не трогает)
/эко релиз ВАЙП       — сделать: резервная копия → вайп → очистка канала команд → памятка

Вести двора: каждый файл news/*.md публикуется ботом один раз (вебхук «Вестник двора»).
Формат файла:
    title: Заголовок
    banner: winter_art/defeat3.jpg     ← необязательно: путь в репозитории или имя баннера (menu, welcome …)
    ping: everyone                     ← необязательно: отметить всех
    after: release                     ← необязательно: ждать /эко релиз ВАЙП
    links: Зал команд=1574168108434718780; Устав=https://…   ← кнопки-ссылки (id канала или адрес)
    ---
    Текст поста (markdown Discord). Строка === делит пост на отдельные блоки.
"""
import asyncio
import os
import re
import zlib
from pathlib import Path

import discord
from discord import app_commands

from . import levels
from .backups import save_backup
from .core import BOT_CHANNEL_ID, DB_PATH, E, ICON_MAP, bot, bot_channel, icon_emoji, iconize, reply

ROOT = Path(__file__).resolve().parents[1]
NEWS_DIR = ROOT / "news"
CRIMSON = discord.Color.from_rgb(150, 30, 40)
GOLD = discord.Color.from_rgb(212, 168, 92)
# что не трогаем при вайпе: служебные метки (id панелей, каналов), журнал модерации,
# магазин админов и очередь удаления каналов
KEEP_TABLES = {"meta", "moderation_events", "shop", "room_cleanup", "sqlite_sequence"}
MEMO_KEY = "cmd_memo_v1_{}"
NEWS_CHANNEL_ID = 1577282786740535356   # 📯 вести двора — пишет только бот
POSTED_KEY = "news_posted:{}"
RELEASE_DONE_KEY = "release_done"
_news_lock = asyncio.Lock()


# ═════════ вайп ═════════
async def wipe_tables(db) -> dict[str, int]:
    """Удаляет все строки из таблиц игроков. Возвращает {таблица: сколько строк было}."""
    async with db.execute("SELECT name FROM sqlite_master WHERE type='table'") as cur:
        tables = [name for (name,) in await cur.fetchall() if name not in KEEP_TABLES]
    counts = {}
    for name in tables:
        async with db.execute(f'SELECT COUNT(*) FROM "{name}"') as cur:
            counts[name] = (await cur.fetchone())[0]
        await db.execute(f'DELETE FROM "{name}"')
    return counts


async def _preview(guild_id: int) -> tuple[int, int, int]:
    async def one(sql):
        async with bot.db.execute(sql, (guild_id,)) as cur:
            return (await cur.fetchone())[0]
    return (await one("SELECT COUNT(*) FROM users WHERE guild_id=?"),
            await one("SELECT COUNT(*) FROM marriages WHERE guild_id=?"),
            await one("SELECT COUNT(*) FROM custom_roles WHERE guild_id=?"))


async def _discord_cleanup(guild: discord.Guild) -> tuple[int, int]:
    """Снимает роль пары, удаляет лав-румы и роли игроков. Возвращает (рум, ролей)."""
    from .marriage import COUPLE_ROLE_ID, delete_retired_room, set_couple_role
    async with bot.db.execute("SELECT a,b,room_id FROM marriages WHERE guild_id=?", (guild.id,)) as cur:
        couples = await cur.fetchall()
    rooms = 0
    for a, b, room_id in couples:
        await set_couple_role(guild.id, (a, b), False)
        if room_id and await delete_retired_room(guild, room_id):
            rooms += 1
    role = guild.get_role(COUPLE_ROLE_ID)   # на случай, если у кого-то роль пары осталась после беты
    for member in list(role.members) if role else []:
        try:
            await member.remove_roles(role, reason="Релиз: вайп")
        except discord.HTTPException:
            pass
    async with bot.db.execute("SELECT role_id FROM custom_roles WHERE guild_id=?", (guild.id,)) as cur:
        role_ids = [rid for (rid,) in await cur.fetchall()]
    removed = 0
    for rid in role_ids:
        r = guild.get_role(rid)
        if r is None:
            continue
        try:
            await r.delete(reason="Релиз: вайп ролей игроков")
            removed += 1
        except discord.HTTPException as ex:
            print("Роль игрока не удалена:", rid, repr(ex))
    return rooms, removed


async def wipe(guild: discord.Guild, discord_too: bool = True) -> str:
    await save_backup(DB_PATH)   # копия в backups/ рядом с базой — на случай отката
    rooms = roles = 0
    if discord_too:
        rooms, roles = await _discord_cleanup(guild)
    async with bot.transaction() as db:
        counts = await wipe_tables(db)
    levels.msg_pending.clear()
    bot.msg_cd.clear()
    from .marriage import room_empty_since
    room_empty_since.clear()
    players = counts.get("users", 0)
    text = f"База очищена: игроков **{players}**, браков **{counts.get('marriages', 0)}**"
    if discord_too:
        text += f", удалено лав-рум **{rooms}**, ролей игроков **{roles}**"
    return text + ". Резервная копия сохранена в backups/."


# ═════════ канал команд: очистка и памятка ═════════
def _banner(key):
    path = getattr(bot, "banners", {}).get(key)
    return path if path and os.path.exists(path) else None


def news_channel(guild: discord.Guild | None):
    ch = guild.get_channel(NEWS_CHANNEL_ID) if guild else None
    return ch if isinstance(ch, discord.TextChannel) else None


class MemoLayout(discord.ui.LayoutView):
    """Памятка в канале команд: баннер, что здесь делать, с чего начать."""
    def __init__(self, guild: discord.Guild | None = None, banner: bool = True):
        super().__init__(timeout=None)
        ui = discord.ui
        if banner:
            self.add_item(ui.MediaGallery(discord.MediaGalleryItem("attachment://menu.jpg")))
        news = news_channel(guild)
        self.add_item(ui.Container(ui.TextDisplay(
            "## Зал команд\n"
            "Здесь двор говорит с ботом **Seikatsu Dealer**. Все команды бота работают только в этом канале — "
            "в других залах бот тихо подскажет дорогу сюда.\n"
            "-# Обычные разговоры — в общих залах: сообщения здесь бот не читает и опыт за них не даёт."),
            accent_colour=CRIMSON))
        self.add_item(ui.Container(ui.TextDisplay(
            "### С чего начать\n"
            "**/меню** — все разделы двора кнопками\n"
            "**/профиль** — уровень, титул, монеты и витрина\n"
            "**/путь** — выбери Знать или Веру: от них зависят титулы\n"
            "**/служба** и **/награда** — жалованье и ежедневная награда\n"
            "**/поручения** — недельные задания с наградой\n"
            "**/помощь** — подробно обо всём"), accent_colour=GOLD))
        self.add_item(ui.Container(ui.TextDisplay(
            "### Как растёт уровень\n"
            "Опыт идёт за общение в залах и время в голосовых каналах. С уровнем открываются титулы, "
            "достижения и роли, а монеты можно тратить на кольца, свои роли и дуэли.\n"
            "### Брак\n"
            "**/брак** — предложение руки и сердца. У пары общий уровень, лав-рума и общие достижения."),
            accent_colour=GOLD))
        tail = f"Новости и ивенты двора — в {news.mention}.\n" if news else ""
        self.add_item(ui.Container(ui.TextDisplay(
            "### Правила зала\n"
            "Не спамь командами и кнопками — у бота есть антиспам. Ошибка или вопрос — пиши страже.\n"
            f"-# {tail}Это сообщение обновляется само."),
            accent_colour=discord.Color.from_rgb(110, 20, 28)))


async def publish_memo(ch: discord.TextChannel):
    from .admin import publish_court_panel
    banner = _banner("menu") or _banner("help")
    await publish_court_panel(ch, MEMO_KEY.format(ch.id), "Привратник двора", "menu", banner,
                              MemoLayout(ch.guild, banner is not None))


async def purge_channel(ch: discord.TextChannel) -> int:
    """Удаляет все сообщения канала (старше 14 дней — по одному, это медленнее)."""
    total = 0
    while True:
        deleted = await ch.purge(limit=500, bulk=True, reason="Релиз: чистый канал команд")
        total += len(deleted)
        if len(deleted) < 500:
            return total


# ═════════ «Вести двора»: посты из news/*.md ═════════
def parse_post(path: Path) -> tuple[dict[str, str], str]:
    """({поле шапки: значение}, текст) из файла news/*.md."""
    head, _, body = path.read_text(encoding="utf-8").partition("\n---\n")
    if not body:   # без шапки — весь файл текст, заголовок из имени
        return {"title": path.stem.split("-", 1)[-1].replace("-", " ").capitalize()}, head.strip()
    meta = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip().lower()] = value.strip()
    meta.setdefault("title", path.stem)
    return meta, body.strip()


def read_post(path: Path) -> tuple[str, str | None, str]:
    """(заголовок, баннер или None, текст) из файла news/*.md."""
    meta, body = parse_post(path)
    return meta["title"], meta.get("banner") or None, body


def post_links(spec: str | None, guild_id: int | None) -> list[tuple[str, str]]:
    """«Зал команд=123; Сайт=https://…» → [(подпись, адрес)]; id канала — ссылка на канал."""
    links = []
    for part in (spec or "").split(";"):
        label, sep, target = part.partition("=")
        label, target = label.strip(), target.strip()
        if not sep or not label or not target:
            continue
        if target.isdigit():
            if not guild_id:
                continue
            target = f"https://discord.com/channels/{guild_id}/{target}"
        if target.startswith(("https://", "http://")):
            links.append((label[:80], target))
    return links[:5]


def _post_banner(spec: str | None):
    if not spec:
        return None
    path = ROOT / spec
    if path.is_file():
        return str(path)
    return _banner(spec)


_ICON_TOKEN = re.compile(r":([a-z0-9_]+):")
_ICON_FALLBACK = {name: u for u, name in ICON_MAP.items()}


def post_icons(text: str) -> str:
    """Иконки бота в посте: :rose: → своя иконка sd_rose; обычные эмодзи — через iconize.
    Если иконки нет — обычный эмодзи из ICON_MAP или ничего."""
    def sub(match):
        name = match.group(1)
        return E(f"sd_{name}") or _ICON_FALLBACK.get(name, "")
    return iconize(_ICON_TOKEN.sub(sub, text)).replace("  ", " ")


def _button(label: str, url: str):
    """Кнопка-ссылка; иконка в начале подписи (:menu: или эмодзи) становится значком кнопки."""
    head, _, rest = label.partition(" ")
    emoji = None
    token = _ICON_TOKEN.fullmatch(head)
    if token and rest:
        custom = E(f"sd_{token.group(1)}")
        emoji = discord.PartialEmoji.from_str(custom) if custom else _ICON_FALLBACK.get(token.group(1))
        label = rest
    elif rest and not any(ch.isalnum() for ch in head):
        emoji, label = icon_emoji(head), rest
    return discord.ui.Button(label=label, url=url, emoji=emoji)


class NewsLayout(discord.ui.LayoutView):
    """Пост вестей: @everyone, баннер, блоки текста (=== между ними) и кнопки-ссылки."""
    def __init__(self, title: str, body: str, banner: str | None,
                 links: list[tuple[str, str]] = (), ping: bool = False):
        super().__init__(timeout=None)
        ui = discord.ui
        if ping:
            self.add_item(ui.TextDisplay("@everyone"))
        if banner:
            self.add_item(ui.MediaGallery(discord.MediaGalleryItem("attachment://" + Path(banner).name)))
        blocks = [b.strip() for b in body.split("\n===\n") if b.strip()] or [""]
        blocks[0] = f"## {title}\n{blocks[0]}".rstrip()
        for i, block in enumerate(blocks):
            self.add_item(ui.Container(ui.TextDisplay(post_icons(block)),
                                       accent_colour=CRIMSON if i % 2 == 0 else GOLD))
        if links:
            self.add_item(ui.ActionRow(*(_button(label, url) for label, url in links)))


def pending_posts(posted: set[str]) -> list[Path]:
    if not NEWS_DIR.is_dir():
        return []
    return [p for p in sorted(NEWS_DIR.glob("*.md"))
            if p.name.lower() != "readme.md" and p.stem not in posted]


def post_hash(path: Path) -> str:
    """Отпечаток поста: меняется при правке файла или набора иконок бота → пост переоформляется."""
    icons = ",".join(sorted(k for k in getattr(bot, "emo", {}) if k.startswith("sd_")))
    return str(zlib.crc32((path.read_text(encoding="utf-8") + "|" + icons).encode("utf-8")))


def _texts(components) -> str:
    out = []
    for c in components or ():
        out.append(getattr(c, "content", "") or "")
        out.append(_texts(getattr(c, "children", None)))
    return "\n".join(out)


async def _find_post(ch: discord.TextChannel, hook: discord.Webhook, title: str) -> int | None:
    """id старого поста этого вебхука по заголовку (для постов, опубликованных до хранения id)."""
    words = title.split(" ", 1)[-1]   # без значка в начале: он мог смениться на иконку
    async for msg in ch.history(limit=100):
        if msg.webhook_id == hook.id and any(
                line.startswith("## ") and line.endswith(words)
                for line in _texts(msg.components).splitlines()):
            return msg.id
    return None


def _render(guild: discord.Guild, meta: dict, body: str):
    banner = _post_banner(meta.get("banner"))
    files = [discord.File(banner, filename=Path(banner).name)] if banner else []
    ping = meta.get("ping", "").lower() in ("everyone", "all", "все")
    view = NewsLayout(meta["title"], body, banner, post_links(meta.get("links"), guild.id), ping)
    return view, files, ping


async def publish_news(guild: discord.Guild, report: list[str] | None = None) -> int:
    """Публикует новые посты news/*.md и переоформляет опубликованные, если файл изменился.
    Возвращает, сколько отправлено новых; что произошло — строками в report и в лог."""
    from .admin import _court_hook
    report = [] if report is None else report

    def note(line):
        report.append(line)
        print("Вести:", line)

    async with _news_lock:
        async with bot.db.execute("SELECT key, value FROM meta WHERE key LIKE 'news_posted:%'") as cur:
            posted = {key.split(":", 1)[1]: value for key, value in await cur.fetchall()}
        ch = news_channel(guild)
        if ch is None or not NEWS_DIR.is_dir():
            if ch is None:
                note(f"канал вестей {NEWS_CHANNEL_ID} не найден")
            return 0
        async with bot.db.execute("SELECT 1 FROM meta WHERE key=?", (RELEASE_DONE_KEY,)) as cur:
            released = await cur.fetchone() is not None
        new = [(path, *parse_post(path)) for path in pending_posts(set(posted))]
        new = [post for post in new if released or post[1].get("after", "").lower() != "release"]
        # «0:…» — прошлая версия не нашла пост: ищем снова; «-1:…» — пост удалён, не трогаем
        changed = [path for path in pending_posts(set()) if path.stem in posted
                   and (posted[path.stem].partition(":")[2] != post_hash(path)
                        or posted[path.stem].startswith("0:"))]
        if not new and not changed:
            return 0
        hook = await _court_hook(ch, "Вестник двора", "welcome")

        async def mark(path, message_id):
            await bot.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                                 (POSTED_KEY.format(path.stem), f"{message_id or 0}:{post_hash(path)}"))
            await bot.db.commit()

        for path in changed:   # правка без нового пинга; не вышло — попробуем при следующем запуске
            meta, body = parse_post(path)
            stored, sep, _ = posted[path.stem].partition(":")   # старый формат — просто «1», без id
            try:
                message_id = int(stored or 0) if sep else 0
                if message_id < 0:   # пост удалён вручную — не трогаем
                    continue
                if not message_id:
                    message_id = await _find_post(ch, hook, meta["title"])
                if not message_id:
                    note(f"«{meta['title']}»: пост вебхука не найден в последних 100 сообщениях канала")
                    continue
                view, files, _ = _render(guild, meta, body)
                await hook.edit_message(message_id, view=view, attachments=files,
                                        allowed_mentions=discord.AllowedMentions.none())
            except discord.NotFound:
                note(f"«{meta['title']}»: пост удалён — правка пропущена")
                await mark(path, -1)
                continue
            except discord.Forbidden as ex:
                note(f"«{meta['title']}»: нет прав (нужно «Читать историю сообщений» в канале вестей): {ex.text}")
                continue
            except Exception as ex:
                note(f"«{meta['title']}»: не отредактирован — {ex!r}")
                continue
            await mark(path, message_id)
            note(f"«{meta['title']}»: пост переоформлен")
        sent = 0
        for path, meta, body in new:
            view, files, ping = _render(guild, meta, body)
            msg = await hook.send(view=view, files=files, wait=True,
                                  allowed_mentions=discord.AllowedMentions(everyone=ping, users=True, roles=False))
            await mark(path, msg.id)
            note(f"«{meta['title']}»: опубликован")
            sent += 1
        return sent


@bot.listen("on_ready")
async def _release_startup():
    for guild in bot.guilds:
        try:
            await publish_news(guild)
        except Exception as ex:
            print("Вести не опубликованы:", repr(ex))
        ch = bot_channel(guild)
        if isinstance(ch, discord.TextChannel):
            try:
                await publish_memo(ch)
            except Exception as ex:
                print("Памятка канала команд не опубликована:", repr(ex))


# ═════════ /эко релиз ═════════
async def _finish_release(inter: discord.Interaction, guild: discord.Guild, summary: str):
    """Долгая часть вне общей очереди команд: очистка канала, памятка, канал вестей."""
    from .chronicle import jlog
    lines = [summary]
    ch = guild.get_channel(BOT_CHANNEL_ID)
    if isinstance(ch, discord.TextChannel):
        try:
            removed = await purge_channel(ch)
            lines.append(f"Канал {ch.mention} очищен: удалено сообщений **{removed}**.")
        except discord.HTTPException as ex:
            lines.append(f"Канал команд очищен не полностью — нужно право «Управлять сообщениями» ({ex}).")
        try:
            await publish_memo(ch)
            lines.append("Памятка опубликована.")
        except Exception as ex:
            lines.append(f"Памятка не опубликована: {ex!r}")
    try:
        await bot.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (RELEASE_DONE_KEY, "1"))
        await bot.db.commit()
        sent = await publish_news(guild)
        if sent:
            lines.append(f"В вестях опубликовано постов: **{sent}**.")
    except Exception as ex:
        lines.append(f"Вести не опубликованы: {ex!r}")
    report = "🧹 **Релиз**\n" + "\n".join(f"• {line}" for line in lines)
    jlog(guild, report, discord.Color.gold())
    try:
        await inter.followup.send(report, ephemeral=True)
    except discord.HTTPException:
        pass   # прошло больше 15 минут — отчёт есть в журнале стражи


@app_commands.command(name="релиз", description="Полный вайп базы игроков и чистый канал команд")
@app_commands.check(lambda inter: _is_admin(inter.user))
@app_commands.describe(подтвердить="Напиши ВАЙП, чтобы выполнить. Без этого — только предпросмотр",
                       роли_и_румы="Удалить роли игроков и лав-румы и снять роль пары (по умолчанию — да)")
async def a_release(inter: discord.Interaction, подтвердить: str = "", роли_и_румы: bool = True):
    players, couples, roles = await _preview(inter.guild_id)
    if подтвердить.strip().upper() != "ВАЙП":
        extra = (f"\n• удалить **{roles}** ролей игроков и лав-румы, снять роль пары"
                 if роли_и_румы else "\n• роли игроков и лав-румы останутся в Discord")
        return await reply(inter, (
            "**Предпросмотр релиза** — пока ничего не сделано.\n"
            f"• сохранить резервную копию базы\n"
            f"• стереть прогресс всех **{players}** игроков: монеты, опыт, пути, достижения, кольца, "
            f"**{couples}** браков, поручения, сезоны, историю монет, ивент Бала{extra}\n"
            f"• очистить <#{BOT_CHANNEL_ID}> полностью и поставить туда памятку\n"
            "• опубликовать в вестях анонс открытия двора (с отметкой всех)\n"
            "-# Устав, гербы, журнал модерации и настройки каналов не трогаются.\n"
            "Чтобы выполнить: `/эко релиз подтвердить: ВАЙП`"), key=None, nav=False, ephemeral=True)
    summary = await wipe(inter.guild, роли_и_румы)
    await reply(inter, f"✅ {summary}\nЧищу канал команд и ставлю памятку — отчёт придёт сюда и в журнал.",
                key=None, nav=False, ephemeral=True)
    asyncio.get_running_loop().create_task(_finish_release(inter, inter.guild, summary))


def _is_admin(member) -> bool:
    """Вайп — только право «Администратор» (у владельца сервера оно есть всегда), не вся стража."""
    return bool(getattr(getattr(member, "guild_permissions", None), "administrator", False))


def _is_staff(member) -> bool:
    from .admin import is_staff
    return is_staff(member)


@app_commands.command(name="вести", description="Опубликовать новые и переоформить изменённые посты вестей")
@app_commands.check(lambda inter: _is_staff(inter.user))
async def a_news(inter: discord.Interaction):
    report: list[str] = []
    try:
        sent = await publish_news(inter.guild, report)
    except Exception as ex:
        report.append(f"ошибка: {ex!r}")
        sent = 0
    lines = "\n".join(f"• {line}" for line in report) or "• всё уже актуально — нечего публиковать и править"
    await reply(inter, f"📯 **Вести двора** · новых постов: **{sent}**\n{lines}",
                key=None, nav=False, ephemeral=True)


def register(group: app_commands.Group):
    group.add_command(a_release)
    group.add_command(a_news)

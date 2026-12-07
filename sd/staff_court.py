"""Раздел «Двор» в /админ: вести, панель меню, роли игроков, летопись и релиз.

Раньше это были отдельные команды /эко …; теперь всё кнопками в одной панели.
"""
import asyncio
import os

import discord

from .admin import StaffSection, edit_staff_page, em, is_staff
from .core import ECON_LOCK, bot

CRIMSON = discord.Color.from_rgb(150, 30, 40)
_background: set[asyncio.Task] = set()   # ссылки на фоновые задачи, чтобы их не собрал сборщик мусора


def is_admin(member) -> bool:
    """Вайп — только право «Администратор» (у владельца сервера оно есть всегда)."""
    return bool(getattr(getattr(member, "guild_permissions", None), "administrator", False))


def _jlog(inter: discord.Interaction, what: str):
    print(f"[АДМИН] {inter.user} ({inter.user.id}): {what}")
    from .chronicle import jlog
    jlog(inter.guild, f"🛠️ {inter.user.mention}: {what}")


def _banner():
    path = getattr(bot, "banners", {}).get("admin")
    return discord.File(path, filename="staff.jpg") if path and os.path.isfile(path) else None


async def post_menu_panel(channel) -> str | None:
    """Постоянное меню с кнопками в канал. Возвращает текст ошибки или None."""
    from .core import V2, build_classic, build_page
    from .menu import menu_page
    try:
        sent = False
        if V2:
            try:
                view, files = build_page(**menu_page())
                await channel.send(view=view, files=files)
                sent = True
            except discord.Forbidden:
                raise
            except Exception as ex:
                print("Панель в новом виде не отправлена:", repr(ex))
        if not sent:
            kw = build_classic(**menu_page())
            await channel.send(embed=kw["embed"], files=kw["attachments"], view=kw["view"])
    except discord.HTTPException:
        return "Не могу написать в этот канал — у бота нет прав."
    return None


class _Owned(discord.ui.View):
    """Общая проверка: панелью пользуется только тот, кто её открыл, и только стража."""
    def __init__(self, owner_id: int, member=None):
        super().__init__(timeout=900)
        self.owner_id, self.member = owner_id, member

    async def interaction_check(self, inter: discord.Interaction) -> bool:
        if inter.user.id == self.owner_id and is_staff(inter.user):
            return True
        await inter.response.send_message("Это не твоя панель", ephemeral=True)
        return False


class CourtView(_Owned):
    def __init__(self, owner_id: int, member=None, *, admin: bool = False):
        super().__init__(owner_id, member)
        self.add_item(StaffSection(owner_id, member, "court"))
        self.b_news.emoji = em("court_event", "📯")
        self.b_panel.emoji = em("menu", "📋")
        self.b_chronicle.emoji = em("adm_log", "📜")
        self.b_release.emoji = em("adm_burn", "🧹")
        self.b_release.disabled = not admin

    async def show(self, inter: discord.Interaction, note: str = ""):
        if not inter.response.is_done():
            await inter.response.defer()
        text = ("**📯 Вести** — опубликовать новые посты из `news/` и переоформить изменённые\n"
                "**📋 Меню сюда** — поставить постоянную панель меню в канал, где открыта Канцелярия\n"
                "**🗑️ Роль игрока** — удалить роль, созданную игроком (выбери её в списке)\n"
                "**📜 Летопись** — перенести записи старой Летописи в Журнал и удалить канал\n"
                "**🧹 Релиз** — полный вайп игроков (только право «Администратор»)")
        if note:
            text += f"\n\n{note}"
        e = discord.Embed(title="Двор", description=text, color=CRIMSON)
        e.set_footer(text="Все действия пишутся в журнал стражи")
        await edit_staff_page(inter, e, _banner(), CourtView(self.owner_id, self.member,
                                                             admin=is_admin(inter.user)))

    @discord.ui.button(label="Вести", style=discord.ButtonStyle.primary, row=1)
    async def b_news(self, inter: discord.Interaction, _):
        await inter.response.defer()
        from .release import publish_news
        report: list[str] = []
        try:
            sent = await publish_news(inter.guild, report)
        except Exception as ex:
            report.append(f"ошибка: {ex!r}")
            sent = 0
        lines = "\n".join(f"• {line}" for line in report) or "• всё уже актуально — нечего публиковать и править"
        _jlog(inter, f"вести: новых постов {sent}")
        await self.show(inter, f"📯 **Вести** · новых постов: **{sent}**\n{lines}")

    @discord.ui.button(label="Меню сюда", style=discord.ButtonStyle.secondary, row=1)
    async def b_panel(self, inter: discord.Interaction, _):
        await inter.response.defer()
        problem = await post_menu_panel(inter.channel)
        if not problem:
            _jlog(inter, f"панель меню поставлена в {inter.channel.mention}")
        await self.show(inter, f"⚠️ {problem}" if problem else
                        "✅ Панель поставлена. Закрепи сообщение, чтобы оно не уезжало.")

    @discord.ui.button(label="Летопись", style=discord.ButtonStyle.secondary, row=1)
    async def b_chronicle(self, inter: discord.Interaction, _):
        async def run(i):
            from .chronicle import move_old_chronicle
            result = await move_old_chronicle(i.guild)
            _jlog(i, f"перенос Летописи: {result}")
            return result
        await Confirm(self, "Перенести Летопись?",
                      "Записи старой Летописи будут скопированы в Журнал, затем старый канал удалится.",
                      "Перенести и удалить", run).show(inter)

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="🗑️ Удалить роль, созданную игроком…", row=2)
    async def pick_role(self, inter: discord.Interaction, select: discord.ui.RoleSelect):
        role = select.values[0]
        async with bot.db.execute("SELECT id FROM custom_roles WHERE guild_id=? AND role_id=?",
                                  (inter.guild_id, role.id)) as cur:
            row = await cur.fetchone()
        if not row:
            return await inter.response.send_message(f"**{role.name}** — не роль игрока, её не трогаю.",
                                                     ephemeral=True)

        async def run(i):
            from .market import delete_role
            if not await delete_role(i.guild, row[0]):
                return "⚠️ Discord не подтвердил удаление роли. Проверь права бота."
            _jlog(i, f"удалена роль игрока **{role.name}**")
            return f"🗑️ Роль **{role.name}** удалена"
        await Confirm(self, "Удалить роль игрока?",
                      f"Роль **{role.name}** пропадёт у всех, кто её носит, и уйдёт из магазина.",
                      "Удалить роль", run).show(inter)

    @discord.ui.button(label="Релиз · вайп", style=discord.ButtonStyle.danger, row=3)
    async def b_release(self, inter: discord.Interaction, _):
        if not is_admin(inter.user):
            return await inter.response.send_message("Вайп — только с правом «Администратор».", ephemeral=True)
        await inter.response.defer()
        from .release import BOT_CHANNEL_ID, _preview
        players, couples, roles = await _preview(inter.guild_id)
        text = ("Пока ничего не сделано. Что произойдёт:\n"
                "• резервная копия базы\n"
                f"• стереть прогресс всех **{players}** игроков: монеты, опыт, пути, достижения, кольца, "
                f"**{couples}** браков, поручения, сезоны, историю монет, ивент Бала\n"
                f"• по желанию — удалить **{roles}** ролей игроков и лав-румы, снять роль пары\n"
                f"• очистить <#{BOT_CHANNEL_ID}> и поставить туда памятку\n"
                "• опубликовать в вестях посты, ждущие релиза\n"
                "-# Устав, гербы, журнал модерации и настройки каналов не трогаются.\n"
                "Для подтверждения нужно будет написать **ВАЙП**.")
        e = discord.Embed(title="🧹 Релиз · вайп", description=text, color=discord.Color.dark_red())
        await edit_staff_page(inter, e, None, ReleaseView(self))


class Confirm(_Owned):
    """Подтверждение действия в той же панели; run(inter) → текст результата."""
    def __init__(self, panel: CourtView, title: str, text: str, label: str, run):
        super().__init__(panel.owner_id, panel.member)
        self.panel, self.title, self.text, self.run = panel, title, text, run
        self.yes.label = label
        self.yes.emoji = em("adm_burn", "✅")
        self.no.emoji = em("cancel", "✖️")

    async def show(self, inter: discord.Interaction):
        await inter.response.defer()
        e = discord.Embed(title=self.title, description=self.text, color=discord.Color.dark_red())
        await edit_staff_page(inter, e, None, self)

    @discord.ui.button(label="Да", style=discord.ButtonStyle.danger)
    async def yes(self, inter: discord.Interaction, _):
        await inter.response.defer()
        try:
            note = await self.run(inter)
        except Exception as ex:
            print("Действие Канцелярии не выполнено:", repr(ex))
            note = f"⚠️ Не вышло: {ex!r}"
        await self.panel.show(inter, note)

    @discord.ui.button(label="Отмена", style=discord.ButtonStyle.secondary)
    async def no(self, inter: discord.Interaction, _):
        await self.panel.show(inter)


class ReleaseView(_Owned):
    def __init__(self, panel: CourtView):
        super().__init__(panel.owner_id, panel.member)
        self.panel = panel
        self.full.emoji = em("adm_burn", "🧹")
        self.keep.emoji = em("inv", "🎭")
        self.no.emoji = em("cancel", "✖️")

    async def interaction_check(self, inter: discord.Interaction) -> bool:
        if not await super().interaction_check(inter):
            return False
        if is_admin(inter.user):
            return True
        await inter.response.send_message("Вайп — только с правом «Администратор».", ephemeral=True)
        return False

    @discord.ui.button(label="Вайп + роли и румы", style=discord.ButtonStyle.danger)
    async def full(self, inter: discord.Interaction, _):
        await inter.response.send_modal(WipeModal(self.panel, True))

    @discord.ui.button(label="Вайп, роли оставить", style=discord.ButtonStyle.danger)
    async def keep(self, inter: discord.Interaction, _):
        await inter.response.send_modal(WipeModal(self.panel, False))

    @discord.ui.button(label="Отмена", style=discord.ButtonStyle.secondary)
    async def no(self, inter: discord.Interaction, _):
        await self.panel.show(inter)


class WipeModal(discord.ui.Modal):
    def __init__(self, panel: CourtView, discord_too: bool):
        super().__init__(title="Подтверждение вайпа", timeout=120)
        self.panel, self.discord_too = panel, discord_too
        self.word = discord.ui.TextInput(label="Напиши ВАЙП", placeholder="ВАЙП", max_length=10)
        self.add_item(self.word)

    async def on_submit(self, inter: discord.Interaction):
        if inter.user.id != self.panel.owner_id or not is_admin(inter.user):
            return await inter.response.send_message("Вайп — только с правом «Администратор».", ephemeral=True)
        if str(self.word.value).strip().upper() != "ВАЙП":
            return await inter.response.send_message("Слово не совпало — вайп отменён.", ephemeral=True)
        await inter.response.defer()
        from .release import _finish_release, wipe
        try:
            async with ECON_LOCK:
                summary = await wipe(inter.guild, self.discord_too)
        except Exception as ex:
            print("Вайп не выполнен:", repr(ex))
            _jlog(inter, f"релиз: вайп НЕ выполнен — {ex!r}")
            note = f"⚠️ Вайп не выполнен, база игроков не тронута: {ex!r}"
            if self.discord_too:
                note += "\nРоли игроков и лав-румы могли удалиться частично — проверь сервер."
            return await self.panel.show(inter, note)
        _jlog(inter, "релиз: вайп выполнен" + (" (с ролями и румами)" if self.discord_too else ""))
        await self.panel.show(inter, f"✅ {summary}\nЧищу канал команд и ставлю памятку — "
                                     "отчёт придёт отдельным сообщением и в журнал.")
        task = asyncio.create_task(_finish_release(inter, inter.guild, summary))
        _background.add(task)
        task.add_done_callback(_background.discard)

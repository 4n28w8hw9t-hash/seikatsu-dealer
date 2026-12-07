import asyncio
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import aiosqlite
import art
import bot as entrypoint  # registers commands and hooks

from sd import core, events, ledger, levels, market, menu, moderation, onboarding, quests, reminders, season, showcase
from sd.backups import save_backup


class ProgressionTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.path = root / "economy.db"
        bot = core.bot
        with (
            patch.object(core, "DATA_DIR", str(root)),
            patch.object(core, "DB_PATH", str(self.path)),
            patch.object(core, "GUILD_ID", None),
            patch.object(levels.tick, "start"),
            patch.object(art, "build_all", return_value={}),
            patch.object(bot, "fetch_application_emojis", AsyncMock(return_value=[])),
            patch.object(bot, "create_application_emoji", AsyncMock(side_effect=SimpleNamespace)),
            patch.object(bot.tree, "sync", AsyncMock()),
        ):
            await bot.setup_hook()
        db_path = patch.object(core, "DB_PATH", str(self.path))
        db_path.start()
        self.addCleanup(db_path.stop)
        self.addAsyncCleanup(bot.db.close)
        self.inter = SimpleNamespace(guild_id=7, user=SimpleNamespace(id=1))

    async def test_new_achievements_use_saved_progress_and_reward_full_collection_once(self):
        from sd import achievements

        g, uid, partner = 7, 1, 2
        await core.bot.get_user(g, uid)
        await core.bot.get_user(g, partner)
        targets = {"pair10", "pair25", "pair50", "season3", "season1", "quests1"}
        prior = achievements.COLLECTION_KEYS - targets
        async with core.bot.transaction() as db:
            await db.execute("UPDATE users SET ach=? WHERE guild_id=? AND user_id=?",
                             (",".join(prior), g, uid))
            await db.execute("INSERT INTO marriages(guild_id,a,b,since,ring,xp) VALUES(7,1,2,1,'silver',?)",
                             (levels.xp_for(50),))
            await db.execute("INSERT INTO season_awards VALUES(7,'2026-10',1,1)")
            await db.execute("INSERT INTO weekly_quests(guild_id,user_id,week,claimed) VALUES(7,1,'2026-10-05',1)")
        released = await asyncio.gather(achievements.unlock(g, uid), achievements.unlock(g, uid))
        granted = [key for batch in released for key in batch]
        self.assertCountEqual(granted, targets | {achievements.COLLECTION_KEY})
        reward = sum(achievements.RARITY[achievements.BY_KEY[key][3]][2] for key in granted)
        self.assertEqual((await core.bot.get_user(g, uid))["balance"], core.START_BALANCE + reward)
        self.assertTrue(set(achievements.COLLECTION_KEYS) <= (await achievements.get_stats(g, uid))["ach"])
        self.assertIn("ach:complete", await showcase.earned(g, uid))
        other = await achievements.unlock(g, partner)
        self.assertTrue({"pair10", "pair25", "pair50"} <= set(other))
        self.assertNotIn("complete", other)

    async def test_release_wipe_clears_players_and_keeps_service_tables(self):
        from sd import release

        await core.bot.adjust_staff_balance(7, 1, 500)
        async with core.bot.transaction() as db:
            await db.execute("INSERT INTO marriages(guild_id,a,b,since,ring,xp) VALUES(7,1,2,1,'silver',0)")
            await db.execute("INSERT INTO meta(key,value) VALUES('rules_v3_1','42')")
            await db.execute("INSERT INTO winter26_rings(g,u) VALUES(7,1)")
            await db.execute("INSERT INTO marriages(guild_id,a,b,since,ring,xp) VALUES(8,1,2,1,'silver',0)")
            await db.execute("INSERT INTO winter26_rings(g,u) VALUES(8,1)")
        await core.bot.adjust_staff_balance(8, 1, 300)   # другой сервер — вайп его не трогает
        self.assertEqual(await release._preview(7), (1, 1, 0))
        guild = SimpleNamespace(id=7)
        with patch.object(release, "save_backup", AsyncMock()) as backup:
            text = await release.wipe(guild, discord_too=False)
        backup.assert_awaited_once()
        self.assertIn("игроков **1**", text)
        self.assertIn("браков **1**", text)
        for table, column in (("users", "guild_id"), ("marriages", "guild_id"),
                              ("winter26_rings", "g"), ("coin_history", "guild_id")):
            async with core.bot.db.execute(f"SELECT {column}, COUNT(*) FROM {table} GROUP BY {column}") as cur:
                self.assertEqual(dict(await cur.fetchall()), {8: 1}, table)
        self.assertEqual((await core.bot.get_user(8, 1))["balance"], core.START_BALANCE + 300)
        async with core.bot.db.execute("SELECT value FROM meta WHERE key='rules_v3_1'") as cur:
            self.assertEqual((await cur.fetchone())[0], "42")
        self.assertEqual((await core.bot.get_user(7, 1))["balance"], core.START_BALANCE)

    async def test_news_posts_parse_and_memo_builds(self):
        from tempfile import TemporaryDirectory
        from sd import release

        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "README.md").write_text("справка", encoding="utf-8")
            (root / "2026-12-05-bal.md").write_text(
                "title: Бал зимней луны\nbanner: menu\n---\nТекст **поста**\n", encoding="utf-8")
            (root / "2026-12-01-start.md").write_text("Просто текст", encoding="utf-8")
            with patch.object(release, "NEWS_DIR", root):
                todo = release.pending_posts({"2026-12-01-start"})
            self.assertEqual([p.name for p in todo], ["2026-12-05-bal.md"])
            self.assertEqual(release.read_post(todo[0]), ("Бал зимней луны", "menu", "Текст **поста**"))
            self.assertEqual(release.read_post(root / "2026-12-01-start.md")[2], "Просто текст")
        if art and release.discord.ui and hasattr(release.discord.ui, "LayoutView"):
            layout = release.MemoLayout(None, banner=False)
            self.assertTrue(layout.children)
            news = release.NewsLayout("Заголовок", "Текст", None)
            self.assertTrue(news.children)
        # настоящий анонс открытия: шапка, отметка всех, кнопки, размер в лимите Discord
        post = Path(release.__file__).resolve().parents[1] / "news" / "2026-12-01-dvor-otkryt.md"
        meta, body = release.parse_post(post)
        self.assertEqual((meta["ping"], meta.get("after")), ("everyone", None))
        self.assertTrue((Path(release.ROOT) / meta["banner"]).is_file())
        links = release.post_links(meta["links"], 1)
        self.assertEqual(len(links), 3)
        self.assertTrue(all(url.startswith("https://discord.com/channels/1/") for _, url in links))
        self.assertLess(len(body) + len(meta["title"]), 4000)
        if art and release.discord.ui and hasattr(release.discord.ui, "LayoutView"):
            view = release.NewsLayout(meta["title"], body, meta["banner"], links, ping=True)
            kinds = [type(item).__name__ for item in view.children]
            self.assertEqual(kinds, ["TextDisplay", "MediaGallery", "Container", "Container",
                                     "Container", "Container", "ActionRow"])

    async def test_news_icons_and_edit_of_published_post(self):
        from sd import release

        emo = {"sd_rose": "<:sdx_rose_1:111>", "sd_court_event": "<:sdx_court_event_2:222222222222222222>"}
        with patch.object(core.bot, "emo", emo, create=True):
            text = release.post_icons("## 🥀 Двор\n### :wb_ball: Бал :court_event:")
            self.assertEqual(text, "## <:sdx_rose_1:111> Двор\n### Бал <:sdx_court_event_2:222222222222222222>")
            button = release._button(":court_event: Зал команд", "https://discord.com/channels/1/2")
            self.assertEqual((button.label, button.emoji.id), ("Зал команд", 222222222222222222))
            self.assertEqual(release._button("🎭 Роли", "https://x.y").label, "Роли")

            with TemporaryDirectory() as folder:
                root = Path(folder)
                post = root / "2026-12-01-open.md"
                post.write_text("title: Двор открыт\nping: everyone\n---\nТекст", encoding="utf-8")
                hook = SimpleNamespace(id=5, send=AsyncMock(return_value=SimpleNamespace(id=900)),
                                       edit_message=AsyncMock())
                guild = SimpleNamespace(id=1)
                with (patch.object(release, "NEWS_DIR", root),
                      patch.object(release, "news_channel", return_value=object()),
                      patch("sd.admin._court_hook", AsyncMock(return_value=hook))):
                    self.assertEqual(await release.publish_news(guild), 1)
                    self.assertTrue(hook.send.call_args.kwargs["allowed_mentions"].everyone)
                    self.assertEqual(await release.publish_news(guild), 0)   # без изменений — тишина
                    hook.edit_message.assert_not_called()
                    post.write_text("title: Двор открыт\nping: everyone\n---\nНовый текст", encoding="utf-8")
                    self.assertEqual(await release.publish_news(guild), 0)
                    args, kwargs = hook.edit_message.call_args
                    self.assertEqual(args[0], 900)
                    self.assertFalse(kwargs["allowed_mentions"].everyone)   # правка не пингует
                    self.assertEqual(hook.send.call_count, 1)
                    # пост из старой версии (в базе «1», без id) — находим его в канале по заголовку
                    await core.bot.db.execute("UPDATE meta SET value='1' WHERE key='news_posted:2026-12-01-open'")
                    text = SimpleNamespace(content="## <:sdx_rose_1:111> Двор открыт\nТекст", children=None)
                    old = SimpleNamespace(id=777, webhook_id=5, components=[SimpleNamespace(content=None,
                                                                                            children=[text])])

                    async def history(limit):
                        yield SimpleNamespace(id=1, webhook_id=None, components=[])
                        yield old
                    channel = SimpleNamespace(history=history)
                    with patch.object(release, "news_channel", return_value=channel):
                        self.assertEqual(await release.publish_news(guild), 0)
                    self.assertEqual(hook.edit_message.call_args.args[0], 777)
                    # пост не нашёлся — не помечаем, попробуем при следующем запуске, причина в отчёте
                    await core.bot.db.execute("UPDATE meta SET value='1' WHERE key='news_posted:2026-12-01-open'")

                    async def empty(limit):
                        return
                        yield
                    report = []
                    with patch.object(release, "news_channel", return_value=SimpleNamespace(history=empty)):
                        await release.publish_news(guild, report)
                    self.assertIn("не найден", report[0])
                    async with core.bot.db.execute(
                            "SELECT value FROM meta WHERE key='news_posted:2026-12-01-open'") as cur:
                        self.assertEqual((await cur.fetchone())[0], "1")

    async def test_marriage_achievement_opens_for_both_partners(self):
        from sd import achievements

        g = 7
        for uid in (1, 2):
            await core.bot.get_user(g, uid)
        async with core.bot.transaction() as db:
            await db.execute("INSERT INTO marriages(guild_id,a,b,since,ring,xp) VALUES(7,1,2,1,'silver',?)",
                             (levels.xp_for(10),))
        # после команды: объявление над карточкой пингует обоих супругов
        inter = SimpleNamespace(guild_id=g, user=SimpleNamespace(id=2, mention="<@2>"),
                                response=SimpleNamespace(is_done=lambda: True),
                                followup=SimpleNamespace(send=AsyncMock()))
        await achievements.notify(inter)
        args, kwargs = inter.followup.send.call_args
        self.assertEqual(args[0], core.iconize("🏅 <@2> и <@1> открывают достижение!"))
        self.assertNotIn("🏅", args[0])   # медаль — своя иконка бота, не эмодзи
        self.assertTrue(kwargs["allowed_mentions"].users)
        self.assertFalse(kwargs["allowed_mentions"].everyone)
        async with core.bot.transaction() as db:   # снова закрыть, чтобы проверить unlock_pair
            await db.execute("UPDATE users SET ach='' WHERE guild_id=?", (g,))
        new, partner, partner_new = await achievements.unlock_pair(g, 1)
        self.assertEqual(partner, 2)
        self.assertTrue({"married", "pair10"} <= set(new) & set(partner_new))
        text = achievements.pair_announce(1, new, partner, partner_new)
        self.assertIn("<@1> и <@2> открывают", text)
        self.assertNotIn("<@2> открывает", text)
        # второй раз — ничего нового и без объявления
        self.assertEqual(await achievements.unlock_pair(g, 2), ([], None, []))

    async def test_rings_purchase_profiles_collection_and_dropdown(self):
        from io import BytesIO
        from PIL import Image
        from sd import economy, marriage

        user = SimpleNamespace(id=1, display_name="Seikatsu", roles=[])
        partner = SimpleNamespace(id=2, display_name="Vera", roles=[])
        inter = SimpleNamespace(guild_id=7, guild=SimpleNamespace(id=7), user=user, extras={})
        await core.bot.adjust_staff_balance(7, 1, 6000)
        before = (await core.bot.get_user(7, 1))["balance"]
        with patch.object(marriage, "reply", AsyncMock()) as sent:
            await asyncio.gather(marriage.ring_action(inter, "buy:gold"), marriage.ring_action(inter, "buy:gold"))
            self.assertEqual(await marriage.get_rings(7, 1), {"gold": 1})
            rows = sent.call_args.kwargs["rows"]
            self.assertIn("profile", rows[1])
            self.assertEqual([opt.value for opt in rows[0][0].options], ["buy:silver", "buy:ruby"])
        self.assertEqual((await core.bot.get_user(7, 1))["balance"], before - 1500)

        async def profile(target):
            with (
                patch.object(economy, "reply", AsyncMock()) as sent,
                patch.object(economy, "member_name", AsyncMock(return_value="Пара")),
                patch.object(economy, "_ranked", AsyncMock(return_value=[])),
                patch.object(art, "profile_card", wraps=art.profile_card) as renderer,
            ):
                await economy.profile.callback(inter, target)
                data = renderer.call_args.args[1]
                image = sent.call_args.kwargs["image"][1]
                return "rings" in data, Image.open(BytesIO(image)).height

        self.assertEqual(await profile(user), (False, 600))
        async with core.bot.transaction() as db:
            await db.execute("INSERT INTO marriages(guild_id,a,b,since,ring,bond_ring,xp) VALUES(7,1,2,42,'ruby','ruby',0)")
        self.assertEqual(await marriage.purchase_ring(7, 2, "gold"), "owned")
        self.assertEqual(await profile(partner), (False, 600))
        custom = {"sd_ring_silver": "<:sd_ring_silver:123456789012345678>", "sd_ring_gold": "<:sd_ring_gold:234567890123456789>"}
        with patch.object(core.bot, "emo", custom):
            select = marriage.ring_action_select("ruby", {"ruby", "gold"}, paired=True)
            self.assertEqual([(opt.value, opt.emoji.id) for opt in select.options],
                             [("buy:silver", 123456789012345678), ("wear:gold", 234567890123456789)])
            self.assertEqual(marriage.gift_ring_select({"gold": 1}).options[0].emoji.id, 234567890123456789)
        with (
            patch.object(marriage, "reply", AsyncMock()),
            patch.object(marriage, "member_name", AsyncMock(return_value="Vera")),
        ):
            await marriage.ring_action(inter, "gift:gold")
            await marriage.ring_action(inter, "wear:gold")
        self.assertEqual(await profile(partner), (False, 600))
        self.assertEqual(await profile(user), (False, 600))
        self.assertEqual((await marriage.get_marriage(7, 1))["ring"], "gold")

    async def test_quest_reward_is_paid_once(self):
        async with core.bot.transaction() as db:
            await db.execute(
                "INSERT INTO weekly_quests(guild_id,user_id,week,work,voice,daily) VALUES(7,1,'2026-11-30',2,720,3)"
            )
        with patch.object(quests, "week_window", return_value=("2026-11-30", 0)), patch.object(
            quests, "show", AsyncMock()
        ):
            await asyncio.gather(quests.claim(self.inter), quests.claim(self.inter))
        self.assertEqual((await core.bot.get_user(7, 1))["balance"], core.START_BALANCE + quests.REWARD)

    async def test_staff_debit_and_role_refund_are_safe(self):
        await core.bot.adjust_staff_balance(7, 1, 200)
        before = (await core.bot.get_user(7, 1))["balance"]
        self.assertFalse(await core.bot.adjust_staff_balance(7, 1, -(before + 1)))
        role = {"id": 99, "role_id": 100, "price": 200, "name": "Цвет"}
        self.assertEqual(await market.reserve_role_purchase(7, 1, role), "reserved")
        self.assertEqual(await market.settle_role_purchase(7, 1, 99, granted=False), "refunded")
        self.assertIsNone(await market.settle_role_purchase(7, 1, 99, granted=False))
        self.assertEqual((await core.bot.get_user(7, 1))["balance"], before)

    async def test_event_cutoff_and_badge(self):
        active = datetime(2026, 12, 7, 23, 59, tzinfo=quests.COURT_TZ).timestamp()
        closed = datetime(2026, 12, 8, 0, 0, tzinfo=quests.COURT_TZ).timestamp()
        async with core.bot.transaction() as db:
            for _ in range(events.PERSONAL_GOAL + 2):   # лишний вклад не засчитывается
                await events.record_contribution(db, 7, 1, active)
            await events.record_contribution(db, 7, 1, closed)
            async with db.execute("SELECT points FROM court_events WHERE guild_id=7 AND user_id=1") as cur:
                self.assertEqual((await cur.fetchone())[0], events.PERSONAL_GOAL)
            await db.execute("INSERT INTO court_events VALUES(7,'2026-12',2,99,0)")   # старый лишний вклад
            self.assertEqual((await events.event_progress(db, 7, "2026-12", 2))[:2],
                             (2 * events.PERSONAL_GOAL, events.PERSONAL_GOAL))
            await db.execute("DELETE FROM court_events WHERE user_id=2")
            helpers = -(-(events.GOAL - events.PERSONAL_GOAL) // events.PERSONAL_GOAL)
            for uid in range(10, 10 + helpers):
                await db.execute("INSERT INTO court_events VALUES(7,'2026-12',?,?,0)", (uid, events.PERSONAL_GOAL))
        with patch.object(events, "event_window", return_value=("2026-12", int(closed), False)), patch.object(
            events, "show", AsyncMock()
        ):
            await asyncio.gather(events.claim(self.inter), events.claim(self.inter))
        self.assertEqual(await events.event_progress(core.bot.db, 7, "2026-12", 1),
                         ((helpers + 1) * events.PERSONAL_GOAL, events.PERSONAL_GOAL, 1))
        self.assertIn("court:event", await showcase.earned(7, 1))

    async def test_first_day_badge_requires_all_steps(self):
        await onboarding.start(7, 1)
        await core.bot.get_user(7, 1)
        await onboarding.open_profile(7, 1)
        await onboarding.unlock(self.inter)
        self.assertNotIn(onboarding.BADGE, await showcase.earned(7, 1))
        await core.bot.set_field(7, 1, path="faith", last_daily=1_900_000_000)
        await onboarding.unlock(self.inter)
        self.assertIn(onboarding.BADGE, await showcase.earned(7, 1))

    async def test_archive_preserves_personal_place(self):
        async with core.bot.transaction() as db:
            for uid, xp in enumerate((300, 250, 200, 150), start=1):
                await db.execute("INSERT INTO season_xp VALUES(7,'2026-11',?,?)", (uid, xp))
        guild = SimpleNamespace(id=7, unavailable=False, chunked=True,
                                get_member=lambda _:SimpleNamespace(bot=False))
        with patch.object(season, "month_window", return_value=("2026-12", 0)), patch.object(
            core.bot, "get_guild", return_value=guild
        ):
            await season.close_seasons()
            await season.close_seasons()
        async with core.bot.db.execute("SELECT place FROM season_results WHERE user_id=4") as cur:
            self.assertEqual(await cur.fetchone(), (4,))

    async def test_dashboard_and_wallet_filters(self):
        user = SimpleNamespace(id=1, display_name="Участник", roles=[])
        self.inter.user = user
        self.inter.guild = SimpleNamespace(id=7)
        week = "2026-11-30"
        async with core.bot.transaction() as db:
            await db.execute("INSERT INTO weekly_quests VALUES(7,1,?,2,440,3,0)", (week,))
            await ledger.record(db, 7, 1, 100, "daily")
            await ledger.record(db, 7, 1, -300, "ring")
        with patch.object(quests, "week_window", return_value=(week, 0)), patch.object(
            menu, "reply", AsyncMock()
        ) as panel, patch.object(core.bot, "banners", {"menu": __file__}, create=True):
            await menu.dashboard(self.inter)
        # только баннер меню, без нарисованной сводки
        self.assertEqual(panel.await_args.kwargs["image"], (core.card_name(__file__), __file__))
        actions = panel.await_args.kwargs["rows"][1]
        self.assertIn("Поручения · 2/3", [getattr(button, "label", "") for button in actions])
        with patch.object(ledger, "send_card", AsyncMock()) as send:
            await ledger.show(self.inter, category="purchases")
        description = send.await_args.args[1].description
        self.assertIn("Покупка кольца", description)
        self.assertNotIn("Ежедневная награда", description)

    async def test_reminder_is_opt_in_and_attempted_once(self):
        member = SimpleNamespace(send=AsyncMock())
        guild = SimpleNamespace(name="Двор", get_member=lambda _:member)
        sunday = datetime(2026, 12, 6, 14, tzinfo=quests.COURT_TZ)
        self.assertFalse(await reminders.enabled(7, 1))
        with patch.object(quests, "show", AsyncMock()):
            await reminders.toggle(self.inter)
        with patch.object(core.bot, "get_guild", return_value=guild), patch.object(
            reminders, "datetime", SimpleNamespace(now=lambda _:sunday)
        ), patch.object(reminders, "_last_scan", None):
            await reminders.send_due()
            reminders._last_scan = None
            await reminders.send_due()
        member.send.assert_awaited_once()

    async def test_moderation_history_filter(self):
        self.inter.response = SimpleNamespace(is_done=lambda:True)
        async with core.bot.transaction() as db:
            await db.execute("INSERT INTO moderation_events VALUES(100,7,1,2,'warn','Флуд',NULL,1800000000)")
            await db.execute("INSERT INTO moderation_events VALUES(101,7,1,2,'ban','Другая причина',NULL,1800000000)")
        with patch.object(moderation, "edit_staff_page", AsyncMock()) as edit:
            await moderation.ModerationLogView(2, subject_id=1, category="warn").show(self.inter)
        description = edit.await_args.args[1].description
        self.assertIn("Флуд", description)
        self.assertNotIn("Другая причина", description)

    async def test_admin_panel_holds_all_staff_tools(self):
        from sd import admin, release, staff_court
        names = {c.name for c in core.bot.tree.get_commands()}
        self.assertIn("админ", names)
        self.assertNotIn("эко", names)   # всё переехало в /админ
        params = {p.name for p in core.bot.tree.get_command("админ").parameters}
        self.assertEqual(params, {"участник", "раздел"})
        section = admin.StaffSection(1, None, "court")
        self.assertEqual([o.value for o in section.options], ["profile", "moderation", "court"])

        staff = SimpleNamespace(id=1, mention="<@1>", guild_permissions=SimpleNamespace(administrator=False),
                                roles=[SimpleNamespace(id=next(iter(admin.ADMIN_ROLES)))])
        boss = SimpleNamespace(id=1, guild_permissions=SimpleNamespace(administrator=True), roles=[])
        self.assertTrue(staff_court.CourtView(1, admin=False).b_release.disabled)
        self.assertFalse(staff_court.CourtView(1, admin=True).b_release.disabled)

        inter = SimpleNamespace(user=staff, guild=SimpleNamespace(id=7), guild_id=7,
                                response=SimpleNamespace(is_done=lambda: True, defer=AsyncMock()))
        view = staff_court.CourtView(1)
        with patch.object(staff_court, "edit_staff_page", AsyncMock()) as edit, \
                patch.object(release, "publish_news", AsyncMock(return_value=2)), \
                patch("sd.chronicle.jlog"):
            await view.b_news.callback(inter)
        page = edit.await_args.args[1]
        self.assertEqual(page.title, "Двор")
        self.assertIn("новых постов: **2**", page.description)
        self.assertTrue(edit.await_args.args[3].b_release.disabled)   # у стражи без «Администратора»

        release_view = staff_court.ReleaseView(view)
        sent = AsyncMock()
        inter.response = SimpleNamespace(send_message=sent)
        self.assertFalse(await release_view.interaction_check(inter))   # вайп — только администратор
        inter.user = boss
        self.assertTrue(await release_view.interaction_check(inter))

    async def test_roles_divider_stops_at_members(self):
        from sd import admin
        staff_div, roles_div = admin.DIVIDERS

        def role(rid, pos):
            return SimpleNamespace(id=rid, position=pos, is_default=lambda: pos == 0,
                                   is_bot_managed=lambda: False, is_integration=lambda: False)
        server = [role(1, 9), role(staff_div, 8), role(2, 7), role(roles_div, 6), role(3, 5),
                  role(admin.MEMBER_ROLE, 4), role(4, 3), role(5, 2), role(6, 0)]
        guild = SimpleNamespace(roles=server, get_role=lambda rid: next((r for r in server if r.id == rid), None))
        sections = admin._sections(guild)
        self.assertEqual(sections[staff_div], {2})
        self.assertEqual(sections[roles_div], {3})   # роли под members (гербы и т.п.) — не в разделе

    async def test_review_fixes(self):
        from sd import games
        # монетка в меню: понятные варианты, остальное — не орёл по умолчанию
        for text, side in (("Орёл", "орёл"), ("орел", "орёл"), (" о ", "орёл"), ("heads", "орёл"),
                           ("Решка!", "решка"), ("р", "решка"), ("tails", "решка"), ("ребро", None)):
            self.assertEqual(menu.coin_side(text), side, text)
        # канал команд: опыт и счётчик сообщений не идут
        author = SimpleNamespace(id=5, bot=False)
        for channel in (SimpleNamespace(id=core.BOT_CHANNEL_ID),
                        SimpleNamespace(id=99, parent_id=core.BOT_CHANNEL_ID)):
            message = SimpleNamespace(author=author, guild=SimpleNamespace(id=7), channel=channel)
            with patch.object(levels, "add_xp", AsyncMock()) as add_xp:
                await levels.on_message(message)
            add_xp.assert_not_awaited()
            self.assertNotIn((7, 5), levels.msg_pending)
        # отказ от уже решённой дуэли — ответ, а не «ошибка взаимодействия»
        view = games.DuelView(SimpleNamespace(id=1), SimpleNamespace(id=2), 10)
        view.done = True
        inter = SimpleNamespace(user=SimpleNamespace(id=2),
                                response=SimpleNamespace(send_message=AsyncMock(), edit_message=AsyncMock()))
        await view.decline.callback(inter)
        inter.response.send_message.assert_awaited_once_with("Дуэль уже решена", ephemeral=True)
        inter.response.edit_message.assert_not_awaited()

    async def test_coin_daily_luck_is_limited(self):
        from sd import games
        await core.bot.adjust_staff_balance(7, 1, 1000)
        heads = SimpleNamespace(value="орёл")
        inter = SimpleNamespace(guild_id=7, user=SimpleNamespace(id=1))
        balance = lambda: core.bot.get_user(7, 1)   # noqa: E731
        start = (await balance())["balance"]
        # 0.52: в удачу дня (55%) — выигрыш, в обычном броске (50%) — проигрыш
        with patch.object(games.random, "random", return_value=0.52), \
                patch.object(games, "send_result", AsyncMock()) as sent:
            await games.coinflip.callback(inter, 200, heads)   # ставка больше 100 — без удачи и не тратит её
            self.assertEqual((await balance())["balance"], start - 200)
            self.assertIn("до 100", sent.await_args.args[4])
            for _ in range(games.LUCKY_FLIPS):
                await games.coinflip.callback(inter, 100, heads)
            self.assertEqual((await balance())["balance"], start - 200 + 100 * games.LUCKY_FLIPS)
            self.assertIn("закончилась", sent.await_args.args[4])
            await games.coinflip.callback(inter, 100, heads)   # удача дня кончилась — 50/50
        self.assertEqual((await balance())["balance"], start - 200 + 100 * (games.LUCKY_FLIPS - 1))
        self.assertEqual(await games.lucky_flips_today(7, 1), games.LUCKY_FLIPS + 1)

    async def test_backup_contains_live_wallet(self):
        await core.bot.adjust_staff_balance(7, 1, 25)
        await save_backup(self.path)
        copy, = self.path.parent.joinpath("backups").glob("*.sqlite")
        async with aiosqlite.connect(copy) as db, db.execute("SELECT balance FROM users") as cur:
            self.assertEqual(await cur.fetchone(), (core.START_BALANCE+25,))

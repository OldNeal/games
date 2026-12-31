import asyncio
import os
import unittest
from copy import deepcopy
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, patch

os.environ.update(bot_token="123456:fake", core_url="http://localhost")

from app.logic import mafia, games
from app.core import client
from app.core.schemas import GameSession
from app.service.games import GamesService
from app.service.mutes import MafiaMutes
from app.validate.games import PartySession
from app.tg.handlers.games import games_router
from app.tg.callback.games import CardsCall, GameCall, HistoryCall, PrivateGameCall, RoleCall, SettingsCall
from app.tg.text.games import GamesText
from app.role_metadata import ROLES
from aiogram.types import Message, CallbackQuery, User, Chat, Update
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage, StorageKey
from datetime import datetime, timezone


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(GamesService, "mutes", MafiaMutes()))
        self.enterContext(patch.object(GamesService, "word_parties", {}))
        GamesService.ready.set()
        GamesService.deadlines.clear()
        GamesService.reminders.clear()
        GamesService.last_words.clear()
        GamesService.end_requests.clear()
        self.addCleanup(GamesService.end_requests.clear)
        self.addCleanup(GamesService.last_words.clear)
        self.bot = AsyncMock()
        self.bot.me.return_value = Obj(username="test_bot")
        self.bot.send_message.return_value = Obj(message_id=7)
        self.row = {}
        self.history = []

        async def create(chat, thread, game, state):
            self.row = dict(id=11, version=1, chat_id=chat, thread_id=thread, game=game, state=deepcopy(state))
            return GameSession.model_validate(deepcopy(self.row))

        async def get(sid):
            self.assertEqual(sid, 11)
            return GameSession.model_validate(deepcopy(self.row))

        async def save(sid, version, state):
            self.assertEqual(version, self.row["version"])
            self.row.update(version=version + 1, state=deepcopy(state))
            self.history.append(deepcopy(state))
            return GameSession.model_validate(deepcopy(self.row))

        self.enterContext(patch.object(client, "game_session_create", create))
        self.enterContext(patch.multiple(client, game_session=get, game_session_update=save, game_account=AsyncMock()))
        self.enterContext(patch.object(mafia.random, "shuffle"))
        self.enterContext(patch.object(games, "now", return_value=1000))
        self.enterContext(patch("app.service.games.now", return_value=1000))

    def message(self, uid, dm=False):
        return Message(
            message_id=1, date=datetime.now(timezone.utc),
            from_user=User(id=uid, first_name=f"<{uid}>", is_bot=False),
            chat=Chat(type="private" if dm else "supergroup", id=uid if dm else -20, title="Группа"),
            message_thread_id=12 if not dm else None, is_topic_message=not dm,
        ).as_(self.bot)

    async def command(self, uid, name, args="", dm=False):
        msg = self.message(uid, dm).model_copy(update={"text": f"/{name} {args}".strip()})
        await games_router.propagate_event(update_type="message", event=msg, bot=self.bot)

    async def private_text(self, uid, text, reply=None):
        msg = self.message(uid, True).model_copy(update={"text": text, "reply_to_message": reply})
        await games_router.propagate_event(update_type="message", event=msg, bot=self.bot)

    async def click(self, uid, action, phase, target=0, dm=False, owner=None, message_id=7):
        fields = dict(action=action, session=11, phase=phase, target=target)
        call = PrivateGameCall(tg_id=owner or uid, **fields) if dm else GameCall(**fields)
        return await self.press(uid, call.pack(), message_id, dm)

    async def press(self, uid, data, message_id, dm=False):
        msg = self.message(uid, dm).model_copy(update={"message_id": message_id})
        query = CallbackQuery(id="1", from_user=msg.from_user, message=msg,
                              chat_instance="1", data=data).as_(self.bot)
        state = FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=99, chat_id=msg.chat.id, user_id=uid))
        with patch.object(CallbackQuery, "answer", new_callable=AsyncMock) as answer:
            await games_router.propagate_event(update_type="callback_query", event=query, bot=self.bot, state=state)
            return answer.await_args.args[0] if answer.await_args.args else None

    async def group_text(self, uid, text, thread=12):
        msg = self.message(uid).model_copy(update={"text": text, "message_thread_id": thread})
        await games_router.propagate_event(update_type="message", event=msg, bot=self.bot)

    async def start_words(self, game, settings=""):
        await self.command(1, game)
        markup = self.bot.send_message.await_args.kwargs["reply_markup"]
        self.assertTrue(all(b.callback_data for line in markup.inline_keyboard for b in line))
        if settings:
            with patch.object(client, "game_sessions", return_value=[await client.game_session(11)]):
                await self.command(1, "settings", settings)
        for uid in (1, 2):
            self.assertIn("Готово", await self.click(uid, "join", 0))
        self.assertIn("не разрешают", await self.click(2, "start", 0))
        self.assertIn("Готово", await self.click(1, "start", 0))
        self.assertNotIn(11, GamesService.deadlines)
        self.assertEqual(self.row["state"]["status"], "playing")
        self.assertTrue(all(c.args[0] == -20 for c in self.bot.send_message.await_args_list))
        return self.row["state"]

    async def test_crocodile_group_answer_and_secret(self):
        s = await self.start_words("crocodile", '{"title":"lotm","end_access":"creator"}')
        uid, word = s["explainer"], s["word"]
        self.assertNotIn(word, self.bot.send_message.await_args.args[1])
        self.assertNotIn(word, await self.click(3 - uid, "secret", 1))
        self.assertIn(word, await self.click(uid, "secret", 1))
        before = self.row["version"]
        await self.group_text(3, word, thread=13)
        await self.group_text(3, "А сколько букв?")
        self.assertEqual(before, self.row["version"])
        await self.group_text(3, word)
        self.assertEqual(self.row["state"]["explainer"], 3)
        self.assertEqual(self.row["state"]["players"]["3"]["score"], 1)
        self.assertIn("&lt;3&gt; — 1", self.bot.send_message.await_args.args[1])
        self.assertIn("последнее", await self.click(uid, "secret", 1))
        await self.command(2, "endgame")
        self.assertEqual(self.row["state"]["status"], "playing")
        await self.command(1, "endgame")
        self.assertEqual(self.row["state"]["status"], "cancelled")
        self.assertIn("Счёт", self.bot.send_message.await_args.args[1])
        self.assertNotIn((-20, 12), GamesService.word_parties)

    async def test_whoami_secret_recovery_and_score(self):
        s = await self.start_words("whoami", '{"score_limit":2}')
        own, other = (p["character"] for p in s["players"].values())
        self.assertNotIn(own, self.bot.send_message.await_args.args[1])
        self.assertIn("присоединитесь", await self.click(3, "secret", 1))
        self.assertIn(other, await self.click(1, "secret", 1))
        self.assertNotIn(own, await self.click(1, "secret", 1))
        await self.click(3, "join", 1)
        await self.click(3, "skip", 1)
        self.assertEqual(self.row["state"]["players"]["3"]["skips"], 1)
        await self.command(3, "leave")
        await self.group_text(1, other)
        self.assertEqual(self.row["state"]["players"]["1"]["score"], 0)
        await self.group_text(1, own)
        new = self.row["state"]["players"]["1"]["character"]
        self.assertNotEqual(new, own)
        GamesService.word_parties.clear()
        service = GamesService(self.bot)
        await service.change(11, service.logic.recover(11, 900), restored=True)
        self.assertIn(new, await self.click(2, "secret", 1))
        await self.command(2, "score")
        self.assertIn("&lt;1&gt; — 1", self.bot.send_message.await_args.args[1])
        await self.group_text(1, new)
        self.assertEqual(self.row["state"]["winners"], [1])
        self.assertIn("Победитель", self.bot.send_message.await_args.args[1])
        self.assertFalse(GamesService.word_parties)

    async def test_competing_guesses_for_one_word(self):
        state = await self.start_words("crocodile")
        # Both messages reach the service before either operation has saved the next round.
        lock = GamesService.locks.setdefault(11, asyncio.Lock())
        async with lock:
            guesses = [asyncio.create_task(self.group_text(uid, state["word"])) for uid in (3, 4)]
            await asyncio.sleep(0)
        await asyncio.gather(*guesses)
        state = self.row["state"]
        self.assertIn(state["explainer"], (3, 4))
        self.assertEqual(sum(p["score"] for p in state["players"].values()), 1)
        self.assertEqual(state["phase"], 2)

    async def test_whoami_skip_cannot_be_replayed(self):
        await self.start_words("whoami")
        self.bot.send_message.return_value = Obj(message_id=8)
        self.assertIn("Готово", await self.click(1, "skip", 1))
        self.assertIn("последнего табло", await self.click(1, "skip", 1))
        self.assertEqual(self.row["state"]["players"]["1"]["skips"], 1)
        self.assertIn("Готово", await self.click(2, "skip", 1, message_id=8))
        self.assertEqual(self.row["state"]["players"]["2"]["skips"], 1)

    async def test_word_settings_buttons_and_admin_start(self):
        await self.command(1, "whoami")
        for uid in (1, 2):
            await self.click(uid, "join", 0)
        with patch.object(client, "game_sessions", side_effect=lambda: [GameSession.model_validate(self.row)]):
            await self.command(1, "settings", '{"start_access":"admin"}')
            service = GamesService(self.bot, user=self.message(1).from_user, message=self.message(1))
            row = (await service.logic.active())[0]
            markup = service.IKB.settings(row, "rules", "input", "title")
            data = next(b.callback_data for line in markup.inline_keyboard for b in line if "Повелитель" in b.text)
            self.assertIn("свой редактор", await self.press(2, data, 8))
            await self.press(1, data, 8)
        self.assertEqual(self.row["state"]["config"]["title"], "lotm")
        self.bot.get_chat_member.return_value = Obj(status="member")
        self.assertIn("не разрешают", await self.click(1, "start", 0))
        self.bot.get_chat_member.return_value = Obj(status="administrator")
        self.assertIn("Готово", await self.click(3, "start", 0))
        await self.command(1, "leave")
        self.assertEqual(self.row["state"]["status"], "finished")

    async def test_whoami_alerts_only_show_other_players(self):
        from app.tg.text import word_games
        from app.logic.word_content import CHARACTERS

        s = await self.start_words("whoami")
        for uid in range(3, len(CHARACTERS)):
            games.word_games.join(s, uid, "🦊" * 60)
        GamesService.schedule(PartySession.model_validate(self.row))
        pages = word_games.page_count(s)
        for page in range(pages):
            result = await self.click(1, "secret", 1, page)
            self.assertLessEqual(len(result.encode("utf-16-le")) // 2, 200)
            self.assertNotIn(s["players"]["1"]["character"], result)
            self.assertIn(s["players"][str(2 + page * word_games.PAGE_SIZE)]["character"], result)

    async def test_mute_only_after_message_in_game_topic(self):
        self.enterContext(patch("app.service.mutes.now", return_value=1000))
        await self.command(1, "mafia")
        with patch.object(client, "game_sessions", return_value=[await client.game_session(11)]):
            await self.command(1, "settings", '{"mute_night": true, "mute_seconds": 90}')
        invite = "join_11_" + self.row["state"]["invite"]
        for uid in range(1, 5):
            await self.command(uid, "start", invite, True)
        await self.click(1, "start", 0)
        self.bot.get_chat_member.return_value = Obj(status="member")

        async def send(uid, thread):
            msg = self.message(uid).model_copy(update={"message_thread_id": thread, "text": "Привет"})
            await games_router.propagate_event(update_type="message", event=msg, bot=self.bot)

        await send(2, 13)
        await send(9, 12)
        self.bot.get_chat_member.assert_not_awaited()
        self.bot.get_chat_member.return_value = Obj(status="restricted")
        await send(3, 12)
        self.bot.get_chat_member.return_value = Obj(status="member")
        self.bot.restrict_chat_member.assert_not_awaited()
        await send(2, 12)
        await send(2, 12)
        self.bot.restrict_chat_member.assert_awaited_once()
        mute = self.bot.restrict_chat_member.await_args.kwargs
        self.assertEqual((mute["chat_id"], mute["user_id"], mute["until_date"]), (-20, 2, 1090))
        self.assertFalse(mute["permissions"].can_send_messages)
        self.bot.get_chat_member.return_value = Obj(
            status="restricted", can_send_messages=False, until_date=datetime.fromtimestamp(1090, timezone.utc),
        )
        await self.click(1, "vote", 1, 4, True)
        await self.click(2, "vote", 1, 1, True)
        self.assertEqual(self.row["state"]["status"], "discussion")
        self.assertEqual(self.bot.restrict_chat_member.await_count, 2)
        self.assertTrue(self.bot.restrict_chat_member.await_args.kwargs["permissions"].can_send_messages)
        await send(2, 12)
        self.assertEqual(self.bot.restrict_chat_member.await_count, 2)

    async def start_spy(self):
        await self.command(1, "spy")
        self.assertEqual(self.row["game"], "spy")
        with patch.object(client, "game_sessions", side_effect=lambda: [GameSession.model_validate(self.row)]):
            await self.command(1, "settings", '{"discussion_seconds": 180}')
        self.assertEqual(self.row["state"]["config"]["discussion_seconds"], 180)
        invite = "join_11_" + self.row["state"]["invite"]
        for uid in range(1, 5):
            await self.command(uid, "start", invite, True)
        self.bot.send_message.reset_mock()
        await self.click(1, "start", 0)
        state = self.row["state"]
        self.assertEqual(state["status"], "discussion")
        self.assertEqual(state["deadline"], 1180)
        sent = {c.args[0]: c for c in self.bot.send_message.await_args_list}
        self.assertEqual(set(sent), {-20, 1, 2, 3, 4})
        self.assertNotIn(state["location"], sent[-20].args[1])
        for uid in range(1, 5):
            buttons = sent[uid].kwargs["reply_markup"].inline_keyboard
            actions = [PrivateGameCall.unpack(b.callback_data).action for line in buttons for b in line]
            self.assertEqual("guess" in actions, uid == state["spy"])
        return state

    async def test_spy_private_guess(self):
        state = await self.start_spy()
        uid = state["spy"]
        target = state["locations"].index(state["location"])
        await self.click(uid, "guess", state["phase"], target)
        await self.click(uid % 4 + 1, "guess", state["phase"], target, dm=True)
        self.assertEqual(self.row["state"]["status"], "discussion")
        await self.click(uid, "locations", state["phase"], 1, dm=True)
        page = self.bot.edit_message_reply_markup.await_args.kwargs
        self.assertEqual(page["chat_id"], uid)
        self.assertEqual(page["reply_markup"].inline_keyboard[0][0].text, state["locations"][8])
        await self.click(uid, "guess", state["phase"], target, dm=True)
        self.assertEqual(self.row["state"]["winner"], "spy")
        self.assertIn(state["location"], self.bot.send_message.await_args.args[1])
        self.assertNotIn(11, GamesService.deadlines)

    async def test_spy_public_vote(self):
        state = await self.start_spy()
        service = GamesService(self.bot)
        with patch.object(games, "now", return_value=1180), patch("app.service.games.now", return_value=1180):
            await service.change(11, service.logic.expire(11))
            vote = self.row["state"]
            self.assertEqual(vote["status"], "vote")
            uid = vote["spy"]
            await self.click(uid, "guess", state["phase"], 0, dm=True)
            await self.click(uid, "vote", vote["phase"], uid % 4 + 1, message_id=999)
            self.assertEqual(self.row["state"]["votes"], {})
            for player in range(1, 5):
                await self.click(player, "vote", vote["phase"], uid if player != uid else uid % 4 + 1)
        self.assertEqual(self.row["state"]["winner"], "town")
        self.assertIn(state["location"], self.bot.send_message.await_args.args[1])

    async def test_bunker_party(self):
        await self.command(1, "bunker")
        self.assertEqual(self.row["game"], "bunker")
        invite = "join_11_" + self.row["state"]["invite"]
        with patch.object(client, "game_sessions", side_effect=lambda: [GameSession.model_validate(self.row)]):
            await self.command(1, "settings", '{"rounds": 1, "specials": false, "secret_vote": true}')
            self.assertEqual(self.row["state"]["config"]["rounds"], 1)
            for uid in range(1, 5):
                await self.command(uid, "start", invite, True)
            await self.click(1, "start", 0)
            state = self.row["state"]
            self.assertEqual(state["status"], "reveal")
            board = next(c for c in self.bot.send_message.await_args_list if "🗂 <b>Раскрытие</b>" in c.args[1])
            links = board.kwargs["reply_markup"].inline_keyboard[0]
            self.assertEqual(links[0].url, "https://t.me/test_bot?start=mygames")
            self.assertEqual(CardsCall.unpack(links[1].callback_data).session, 11)
            await self.command(1, "start", "mygames", True)
            card = self.bot.send_message.await_args
            self.assertEqual(card.args[0], 1)
            button = card.kwargs["reply_markup"].inline_keyboard[0][0]
            reveal = PrivateGameCall.unpack(button.callback_data)
            await self.click(1, "reveal", reveal.phase, reveal.target, dm=True)
            selected = self.row["state"]
            profession = selected["players"]["1"]["profile"]["profession"]
            self.bot.send_message.return_value = Obj(message_id=8)
            await self.press(2, links[1].callback_data, 7)
            panel = self.bot.send_message.await_args
            self.assertEqual((panel.args[0], panel.kwargs["message_thread_id"]), (-20, 12))
            self.assertIn("Пока ничего не раскрыто", panel.args[1])
            self.assertNotIn(profession, panel.args[1])
            self.bot.send_message.return_value = Obj(message_id=7)
            self.assertFalse(selected["events"])
            service = GamesService(self.bot)
            await service.change(11, service.logic.recover(11, 1000), restored=True)
            self.assertEqual(self.row["state"]["pending"], selected["pending"])
            for uid in range(2, 5):
                await self.click(uid, "reveal", reveal.phase, reveal.target, dm=True)
            sent_count = self.bot.send_message.await_count
            await self.press(2, links[1].callback_data, 7)
            self.assertEqual(self.bot.send_message.await_count, sent_count)
            updated = self.bot.edit_message_text.await_args
            self.assertEqual(updated.kwargs["message_id"], 8)
            cards = updated.args[0]
            self.assertIn(f"<b>&lt;1&gt;</b>\n<blockquote expandable>Профессия — {profession}</blockquote>", cards)
            self.assertNotIn("Тайна —", cards)
            self.assertNotIn("Профессия —", GamesText.board(self.row["state"], 10))
            self.assertIn(profession, GamesText.history_pages(self.row["state"])[0])
            self.assertEqual(self.row["state"]["status"], "discussion")
            close = updated.kwargs["reply_markup"].inline_keyboard[-1][-1]
            await self.press(2, close.callback_data, 8)
            self.bot.delete_message.assert_awaited_once_with(chat_id=-20, message_id=8)
            self.assertNotIn("cards_message", self.row["state"])
            for step in range(10):
                state = self.row["state"]
                if state["status"] == "finished":
                    break
                if step == 1:
                    self.assertEqual(state["status"], "vote")
                    await self.click(1, "vote", state["phase"], 2)
                    self.assertFalse(self.row["state"]["votes"])
                    await self.click(1, "vote", state["phase"], 2, dm=True)
                    self.assertEqual(self.row["state"]["votes"], {"1": 2})
                with patch.object(games, "now", return_value=state["deadline"]):
                    await service.change(11, service.logic.expire(11))
            self.assertEqual(self.row["state"]["status"], "finished")
            self.assertNotIn(11, GamesService.deadlines)
            self.assertEqual(len(self.row["state"]["survivors"]), 2)
            summaries = [call.args[0] for call in self.bot.edit_message_text.await_args_list
                         if "голосование завершено" in call.args[0].lower()]
            self.assertEqual(len(summaries), len(self.row["state"]["results"]))
            self.assertNotIn("→", summaries[0])

    async def test_bunker_cards_fit_telegram_limit(self):
        from app.logic import bunker

        state = bunker.new(1, 1000)
        state["title"] = "Группа"
        for uid in range(1, 17):
            bunker.join(state, uid, "<" * 60)
        bunker.start(state, 1001)
        for player in state["players"].values():
            player["revealed"] = list(player["profile"])
        board = GamesText.board(state, 20)
        self.assertLessEqual(len(board.encode("utf-16-le")), 8192)
        self.assertNotIn("<" * 60, board)
        pages = list(GamesText.bunker_cards(state))
        self.assertEqual(sum(page.count("<blockquote expandable>") for page in pages), 16)
        for page in pages:
            self.assertLessEqual(len(page.encode("utf-16-le")), 8192)
            self.assertEqual(page.count("<blockquote expandable>"), page.count("</blockquote>"))

    async def test_lobby_controls_for_both_games(self):
        for game in ("mafia", "bunker"):
            with self.subTest(game=game):
                await self.command(1, game)
                original = self.row["state"]["deadline"]
                self.bot.get_chat_member.return_value = Obj(status="member")
                self.assertIn("администратор", await self.click(2, "extend", 0))
                self.assertEqual(self.row["state"]["deadline"], original)
                await self.click(1, "extend", 0)
                self.assertEqual(self.row["state"]["deadline"], original + 180)
                original_config = deepcopy(self.row["state"]["config"])
                await self.click(1, "manual", 0)
                self.assertTrue(self.row["state"]["manual_lobby"])
                self.assertNotIn(11, GamesService.deadlines)
                self.assertEqual(self.row["state"]["config"], original_config)
                self.assertIn("без таймера", self.bot.edit_message_text.await_args.args[0])
                self.assertIn("без таймера", await self.click(1, "extend", 0))
                service = GamesService(self.bot)
                await service.change(11, service.logic.recover(11, 1000), restored=True)
                self.assertNotIn(11, GamesService.deadlines)
                await self.click(1, "manual", 0)
                self.assertFalse(self.row["state"]["manual_lobby"])
                self.assertEqual(self.row["state"]["deadline"], 1000 + original_config["lobby_seconds"])
                self.assertEqual(GamesService.deadlines[11], self.row["state"]["deadline"])
                await self.click(1, "manual", 0)
                invite = "join_11_" + self.row["state"]["invite"]
                for uid in range(1, 5):
                    await self.command(uid, "start", invite, True)
                await self.click(1, "start", 0)
                self.assertNotEqual(self.row["state"]["status"], "lobby")
                GamesService.deadlines.clear()

    async def test_wiki_navigation(self):
        await self.command(1, "games", dm=True)
        menu = self.bot.send_message.await_args.kwargs["reply_markup"]
        self.assertIn("📚 Справка", [button.text for row in menu.inline_keyboard for button in row])
        for page, title in (("wiki", "Справка по играм"), ("wiki_mafia", "Мафия"),
                            ("wiki_bunker", "Бункер"), ("wiki_menu", "Привет")):
            msg = self.message(1, True)
            query = CallbackQuery(id="1", from_user=msg.from_user, message=msg,
                                  chat_instance="1", data=RoleCall(role=page).pack()).as_(self.bot)
            with patch.object(CallbackQuery, "answer", new_callable=AsyncMock) as answer:
                await games_router.propagate_event(update_type="callback_query", event=query, bot=self.bot)
                answer.assert_awaited_once()
            self.assertIn(title, self.bot.edit_message_text.await_args.args[0])
            self.assertIsNotNone(self.bot.edit_message_text.await_args.kwargs["reply_markup"])

    async def test_group_and_dm_flow(self):
        await self.command(1, "mafia")
        self.bot.pin_chat_message.assert_awaited_once_with(chat_id=-20, message_id=7, disable_notification=True)
        self.assertEqual(self.row["thread_id"], 12)
        url = self.bot.send_message.await_args.kwargs["reply_markup"].inline_keyboard[0][0].url
        await self.command(9, "start", "join_11_fake", True)
        self.assertFalse(self.row["state"]["players"])
        await asyncio.gather(*(self.command(i, "start", url.split("=")[1], True)
                               for i in range(1, 5)))
        self.assertEqual(len(self.row["state"]["players"]), 4)
        self.assertIn("Роли при старте", self.bot.edit_message_text.await_args.args[0])
        self.assertIn("🩺 Доктор", self.bot.edit_message_text.await_args.args[0])
        self.assertIn("создатель", await self.click(2, "start", 0))
        await self.click(1, "start", 0)
        self.bot.unpin_chat_message.assert_awaited_once_with(chat_id=-20, message_id=7)
        self.bot.edit_message_text.reset_mock()
        self.assertEqual(self.row["state"]["status"], "night")
        self.assertIn("после завершения", await self.history_click())
        night = next(c for c in self.bot.send_message.await_args_list if "Ночь 1 · Начало" in c.args[1])
        private_url = "https://t.me/test_bot"
        self.assertEqual(night.kwargs["reply_markup"].inline_keyboard[0][0].url, private_url)
        start = night.args[1]
        self.assertIn("Живы · 4", start)
        self.assertIn("Выбыли · 0", start)
        self.assertIn("Мирный житель × 2", start)
        self.assertIn("другому", await self.click(1, "vote", 1, 4, True, owner=2))
        self.assertIn("Ход принят", await self.click(1, "vote", 1, 4, True))
        self.bot.edit_message_text.assert_not_awaited()
        confirmation = self.bot.send_message.await_args_list[-2]
        self.assertEqual(confirmation.args[0], 1)
        self.assertIn("Ход принят", confirmation.args[1])
        self.assertIn("Цель мафии — <b>&lt;4&gt;</b>", confirmation.args[1])
        edited = self.bot.edit_message_reply_markup.await_args.kwargs
        self.assertEqual((edited["chat_id"], edited["message_id"]), (1, 7))
        buttons = edited["reply_markup"].inline_keyboard
        self.assertEqual([row[0].text for row in buttons], ["🚪 Выйти из партии"])
        self.assertIn("уже принят", await self.click(1, "selected", 1, dm=True))
        self.assertIn("отменить", await self.click(1, "vote", 1, 3, True))
        notice = self.bot.send_message.await_args
        self.assertEqual(notice.args[0], -20)
        self.assertEqual(notice.args[1], "🕶 Мафия сходила.")
        with patch("app.service.games.now", return_value=1100):
            await GamesService(self.bot).remind(11)
            await GamesService(self.bot).remind(11)
        reminders = [c.args[0] for c in self.bot.send_message.await_args_list if "До конца ночи" in c.args[1]]
        self.assertEqual(reminders, [2])
        with patch.object(client, "game_sessions", return_value=[await client.game_session(11)]):
            await self.command(1, "mygames", dm=True)
        card = self.bot.send_message.await_args
        self.assertIn("Ход принят", card.args[1])
        self.assertEqual(len(card.kwargs["reply_markup"].inline_keyboard), 1)
        await self.click(2, "vote", 1, 1, True)
        self.bot.edit_message_text.assert_not_awaited()
        self.assertIsNone(self.bot.edit_message_reply_markup.await_args.kwargs["reply_markup"])
        self.assertTrue(any(c.args[0] == 2 and "Проверка — <b>&lt;1&gt;</b>" in c.args[1]
                            for c in self.bot.send_message.await_args_list))
        end = next(c.args[1] for c in self.bot.send_message.await_args_list if "Ночь 1 · Завершена" in c.args[1])
        self.assertIn("Живы · 3</b>\n1. &lt;1&gt;\n2. &lt;2&gt;", end)
        self.assertIn("Мирный житель × 1 · 🕶 Мафия × 1", end)
        self.assertIn("Выбыли · 1</b>\n1. &lt;4&gt;", end)
        self.assertIn("Мирный житель × 1", end)
        self.assertNotIn("&lt;1&gt; — 🕶", end)
        self.assertEqual(self.bot.send_message.await_args.args[0], 4)
        self.assertIn("Последние слова", self.bot.send_message.await_args.args[1])
        self.assertEqual(self.row["state"]["status"], "discussion")
        self.assertIn("устарело", await self.click(1, "vote", 2, 1))
        discussion = self.bot.send_message.await_args_list[-2]
        self.assertIn("Обсуждение", discussion.args[1])
        self.assertEqual(discussion.kwargs["reply_markup"].inline_keyboard[0][0].url, private_url)
        self.assertIn("устарела", await self.click(1, "vote", 1, 2, True))
        checks = [c.args[0] for c in self.bot.send_message.await_args_list if "Проверка ·" in c.args[1]]
        self.assertEqual(checks, [2])
        service = GamesService(self.bot)
        with patch.object(games, "now", return_value=1060):
            await service.change(11, service.logic.expire(11))
        self.assertEqual(self.row["state"]["status"], "day")
        self.assertIn("Голосование открыто", self.bot.send_message.await_args.args[1])
        keyboard = self.bot.send_message.await_args.kwargs["reply_markup"].inline_keyboard
        self.assertEqual(keyboard[-1][0].url, private_url)
        self.assertEqual(keyboard[-2][0].text, "🤚 Не голосовать")
        self.assertEqual(GameCall.unpack(keyboard[-2][0].callback_data).target, 0)
        self.assertNotIn("Завершить", str(keyboard))
        self.assertIn("устарело", await self.click(1, "vote", 3, 1, message_id=6))
        self.assertFalse(self.row["state"]["votes"])
        self.bot.edit_message_reply_markup.assert_awaited_with(chat_id=-20, message_id=6)
        self.assertIn("воздержались", await self.click(1, "vote", 3, 0))
        self.assertIn("Воздержались · 1", self.bot.edit_message_text.await_args.args[0])
        self.assertIn("Ещё не голосовали</b>\n&lt;2&gt;, &lt;3&gt;", self.bot.edit_message_text.await_args.args[0])
        self.assertIn("&lt;1&gt; воздержался", self.bot.send_message.await_args.args[1])
        await self.click(1, "vote", 3, 1)
        self.assertIn("Воздержались · 0", self.bot.edit_message_text.await_args.args[0])
        self.assertIn("&lt;1&gt; — 1", self.bot.edit_message_text.await_args.args[0])
        for uid in (2, 3):
            await self.click(uid, "vote", 3, 1)
        self.assertIn("&lt;2&gt; проголосовал за &lt;1&gt;", self.bot.send_message.await_args_list[-3].args[1])
        self.assertIn("&lt;1&gt; изменил голос за &lt;1&gt;", self.bot.send_message.await_args_list[-4].args[1])
        self.assertEqual(self.row["state"]["status"], "confirm")
        confirmation = self.bot.send_message.await_args
        self.assertIn("Исключить &lt;1&gt;?", confirmation.args[1])
        buttons = confirmation.kwargs["reply_markup"].inline_keyboard[0]
        self.assertEqual(confirmation.kwargs["reply_markup"].inline_keyboard[1][0].url, private_url)
        self.assertEqual([b.text for b in buttons], ["👍 Исключить", "👎 Оставить"])
        self.assertIn("не можете", await self.click(1, "confirm", 4, 1))
        await self.click(2, "confirm", 4, 0)
        self.assertIn("👎 Оставить · 1", self.bot.edit_message_text.await_args.args[0])
        await self.click(2, "confirm", 4, 1)
        await self.click(3, "confirm", 4, 1)
        self.assertEqual(self.row["state"]["status"], "finished")
        self.assertNotIn(11, GamesService.deadlines)
        results = self.bot.send_message.await_args_list[-2].args[1]
        self.assertIn("👍 Исключить · 2", self.bot.edit_message_text.await_args.args[0])
        self.assertEqual(self.bot.send_message.await_args_list[-2].kwargs["reply_markup"].inline_keyboard[0][0].text,
                         "📖 Хроника")
        await self.history_click()
        page = self.bot.send_message.await_args.args[1]
        self.assertIn("Хроника · Раунд 1", page)
        self.assertIn("Комиссар · &lt;2&gt; → &lt;1&gt;", page)
        self.assertIn("изменил голос", page)
        self.bot.id = 99
        reply = self.message(1, True).model_copy(update={
            "from_user": User(id=99, first_name="Амон", is_bot=True), "message_id": 7,
            "text": "🕯 Последние слова",
        })
        await self.private_text(1, "Прощайте <город>", reply)
        await self.private_text(1, "Второе сообщение", reply)
        self.assertNotIn((1, 7), GamesService.last_words)
        self.assertTrue(any(c.args[0] == -20 and "Прощайте &lt;город&gt;" in c.args[1]
                            for c in self.bot.send_message.await_args_list))
        self.assertEqual(self.row["state"]["winner"], "town")
        self.assertIn("Мирные победили!", results)
        winners, others = results.split("Остальные игроки")
        self.assertIn("Победители", winners)
        self.assertIn("&lt;2&gt; — 🔎 Комиссар", winners)
        self.assertIn("&lt;4&gt; — 🏘 Мирный житель · выбыл", winners)
        self.assertIn("&lt;1&gt; — 🕶 Мафия", others)
        for call in self.bot.send_message.await_args_list:
            self.assertNotIn("№11", call.args[1])

    async def history_click(self):
        msg = self.message(1)
        query = CallbackQuery(id="1", from_user=msg.from_user, message=msg,
                              chat_instance="1", data=HistoryCall(session=11).pack()).as_(self.bot)
        with patch.object(CallbackQuery, "answer", new_callable=AsyncMock) as answer:
            await games_router.propagate_event(update_type="callback_query", event=query, bot=self.bot)
            return answer.await_args.args[0] if answer.await_args.args else None

    def test_lineup_and_history_pages(self):
        self.assertIn("Ещё один игрок — 🔪 Маньяк", GamesText.lineup(8))
        self.assertNotIn("Ещё один игрок", GamesText.lineup(15))
        pages = GamesText.history_pages({"history": {"1": ["<игрок>" * 10] * 100, "2": ["Конец"]}})
        self.assertTrue(all(len(page) <= 3500 for page in pages))
        self.assertIn("Раунд 2", pages[-1])

    async def test_mafia_chat_only_living_allies(self):
        state = mafia.new(1, 1000)
        for uid in range(1, 11):
            mafia.join(state, uid, f"Игрок {uid}")
        mafia.start(state, 1000)
        state["title"] = "Группа"
        state["players"]["3"]["alive"] = False
        self.row = dict(id=11, version=1, chat_id=-20, thread_id=12, game="mafia", state=state)
        with patch.object(client, "game_sessions", return_value=[await client.game_session(11)]):
            await self.private_text(1, "Привет <друг>")
            await self.private_text(3, "Я выбыл")
            await self.private_text(4, "Я комиссар")
        messages = self.bot.send_message.await_args_list
        self.assertEqual([c.args[0] for c in messages], [2, 1])
        self.assertIn("Привет &lt;друг&gt;", messages[0].args[1])
        self.assertFalse(self.history)

    async def test_chat_selects_one_party_by_card(self):
        state = mafia.new(1, 1000)
        for uid in range(1, 8):
            mafia.join(state, uid, f"Игрок {uid}")
        mafia.start(state, 1000)
        state["title"] = "Группа"
        self.row = dict(id=11, version=1, chat_id=-20, thread_id=12, game="mafia", state=state)
        first = await client.game_session(11)
        second = first.model_copy(update={"id": 12, "chat_id": -21}, deep=True)
        self.bot.id = 99
        with patch.object(client, "game_sessions", return_value=[first, second]):
            await self.command(1, "mygames", dm=True)
            markup = self.bot.send_message.await_args_list[0].kwargs["reply_markup"]
            reply = self.message(1, True).model_copy(update={
                "from_user": User(id=99, first_name="Амон", is_bot=True), "reply_markup": markup,
            })
            self.bot.send_message.reset_mock()
            await self.private_text(1, "Без выбора")
            self.bot.send_message.assert_not_awaited()
            await self.private_text(1, "В первую партию", reply)
            self.assertEqual([c.args[0] for c in self.bot.send_message.await_args_list], [2, 1])
            self.bot.send_message.reset_mock()
            first.state["phase"] += 1
            await self.private_text(1, "Старый ответ", reply)
            self.bot.send_message.assert_not_awaited()

    async def test_role_buttons(self):
        self.enterContext(patch.object(client, "game_sessions", return_value=[]))
        await self.command(1, "roles")
        markup = self.bot.send_message.await_args.kwargs["reply_markup"]
        keys = [button.callback_data for row in markup.inline_keyboard for button in row]
        self.assertEqual({RoleCall.unpack(key).role for key in keys}, set(ROLES))
        msg = self.message(1)
        for key in keys:
            query = CallbackQuery(id="1", from_user=msg.from_user, message=msg,
                                  chat_instance="1", data=key).as_(self.bot)
            with patch.object(CallbackQuery, "answer", new_callable=AsyncMock) as answer:
                await games_router.propagate_event(update_type="callback_query", event=query, bot=self.bot)
                self.assertTrue(answer.await_args.kwargs["show_alert"])
                team = "Мафия" if RoleCall.unpack(key).role in mafia.MAFIA_ROLES else "Мирный"
                if RoleCall.unpack(key).role in ("clown", "maniac"):
                    team = "Сам за себя"
                self.assertIn(f"\n{team} ·", answer.await_args.args[0])
                self.assertLessEqual(len(answer.await_args.args[0]), 200)

    async def test_settings_groups_fit_three_buttons_per_row(self):
        from app.logic import bunker_config, configuration
        from app.tg.buttons.games import GamesIKB

        for game, catalog in (("mafia", configuration), ("bunker", bunker_config)):
            row = Obj(id=11, game=game, state={"config": catalog.DEFAULTS, "config_revision": 0})
            markup = GamesIKB(1).settings(row, next(iter(catalog.GROUPS)))
            group_rows = []
            for line in markup.inline_keyboard:
                if all(SettingsCall.unpack(button.callback_data).action == "show"
                       and not SettingsCall.unpack(button.callback_data).key for button in line):
                    group_rows.append(line)
            self.assertEqual(sum(map(len, group_rows)), len(catalog.GROUPS))
            self.assertTrue(all(len(line) <= 3 for line in group_rows))

    async def test_settings_editor_and_json(self):
        await self.command(1, "mafia")
        markup = self.bot.send_message.await_args.kwargs["reply_markup"]
        self.assertIn("⚙️ Настройки", [b.text for line in markup.inline_keyboard for b in line])
        with patch.object(client, "game_sessions", side_effect=lambda: [GameSession.model_validate(self.row)]):
            await self.command(1, "settings", '{"night_seconds": 90, "early_start": false}')
            self.assertEqual(self.row["state"]["config"]["night_seconds"], 90)
            self.assertFalse(self.row["state"]["config"]["early_start"])
            self.bot.get_chat_member.return_value = Obj(status="member")
            await self.command(2, "settings", '{"night_seconds": 60}')
            self.assertEqual(self.row["state"]["config"]["night_seconds"], 90)
            self.bot.get_chat_member.return_value = Obj(status="administrator")
            await self.command(2, "settings", '{"night_seconds": 75}')
            self.assertEqual(self.row["state"]["config"]["night_seconds"], 75)
            await self.command(1, "settings")
            markup = self.bot.send_message.await_args.kwargs["reply_markup"]
            state = FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=99, chat_id=-20, user_id=1, thread_id=12))

            async def press(action, key=""):
                nonlocal markup
                button = next(b for line in markup.inline_keyboard for b in line
                              if (call := SettingsCall.unpack(b.callback_data)).action == action and call.key == key)
                query = CallbackQuery(id="1", from_user=self.message(1).from_user, message=self.message(1),
                                      chat_instance="1", data=button.callback_data).as_(self.bot)
                with patch.object(CallbackQuery, "answer", new_callable=AsyncMock):
                    await games_router.propagate_event(update_type="callback_query", event=query, bot=self.bot,
                                                       state=state, raw_state=await state.get_state())
                markup = self.bot.edit_message_text.await_args.kwargs["reply_markup"]

            async def enter(text):
                nonlocal markup
                msg = self.message(1).model_copy(update={"text": text})
                await games_router.propagate_event(update_type="message", event=msg, bot=self.bot,
                                                   state=state, raw_state=await state.get_state())
                markup = self.bot.edit_message_text.await_args.kwargs["reply_markup"]

            await press("input", "night_seconds")
            self.assertIn("Введите новое значение", self.bot.edit_message_text.await_args.args[0])
            await enter("2000")
            self.assertIsNotNone(await state.get_state())
            self.assertEqual(self.row["state"]["config"]["night_seconds"], 75)
            await enter("85")
            self.assertEqual(self.row["state"]["config"]["night_seconds"], 85)
            self.assertIsNone(await state.get_state())
            await press("input", "night_seconds")
            await press("default", "night_seconds")
            self.assertEqual(self.row["state"]["config"]["night_seconds"], 120)
            self.assertIsNone(await state.get_state())
            await press("json")
            await press("json_input")
            await enter("{night_seconds: 85, day_seconds: 60}")
            self.assertEqual(self.row["state"]["config"]["night_seconds"], 85)
            await press("show")
            await press("reset")
            self.assertEqual(self.row["state"]["config"]["night_seconds"], 120)
            self.assertFalse(self.row["state"]["config"]["early_start"])
            await press("reset_all")
            self.assertTrue(self.row["state"]["config"]["early_start"])
            await self.command(1, "settings", '{"night_seconds": 80, "max_players": 2}')
            self.assertEqual(self.row["state"]["config"]["night_seconds"], 120)

    async def test_settings_input_is_scoped_to_user_and_topic(self):
        from app.tg.handlers.base import base_router
        from config import dp

        self.bot.id = 99
        if not dp.sub_routers:
            dp.include_router(base_router)
        await self.command(1, "mafia")
        with patch.object(client, "game_sessions", side_effect=lambda: [GameSession.model_validate(self.row)]):
            await self.command(1, "settings")
            markup = self.bot.send_message.await_args.kwargs["reply_markup"]
            button = next(b for line in markup.inline_keyboard for b in line
                          if SettingsCall.unpack(b.callback_data).key == "night_seconds")
            msg = self.message(1)
            query = CallbackQuery(id="1", from_user=msg.from_user, message=msg,
                                  chat_instance="1", data=button.callback_data)
            with patch.object(CallbackQuery, "answer", new_callable=AsyncMock):
                await dp.feed_update(self.bot, Update(update_id=1, callback_query=query))
            for index, (uid, thread, value, expected) in enumerate(
                [(2, 12, 45, 120), (1, 13, 65, 120), (1, 12, 83, 83), (1, 12, 91, 83)], 2
            ):
                msg = self.message(uid).model_copy(update={"message_thread_id": thread, "text": str(value)})
                await dp.feed_update(self.bot, Update(update_id=index, message=msg))
                self.assertEqual(self.row["state"]["config"]["night_seconds"], expected)

    async def test_creator_and_admin_can_cancel_lobby(self):
        for game in ("mafia", "bunker", "spy", "crocodile", "whoami"):
            with self.subTest(game=game):
                await self.command(1, game)
                markup = self.bot.send_message.await_args.kwargs["reply_markup"]
                button = next(b for line in markup.inline_keyboard for b in line if "Отменить набор" in b.text)
                self.bot.get_chat_member.return_value = Obj(status="member")
                self.assertIn("создатель", await self.press(2, button.callback_data, 7))
                self.assertIn("устарела", await self.press(1, button.callback_data, 8))
                self.assertEqual(self.row["state"]["status"], "lobby")
                self.assertIn("Набор отменён", await self.press(1, button.callback_data, 7))
                self.assertEqual(self.row["state"]["status"], "cancelled")
                self.assertNotIn(11, GamesService.deadlines)
                self.assertNotIn((-20, 12), GamesService.word_parties)
                self.bot.unpin_chat_message.assert_awaited_with(chat_id=-20, message_id=7)
                self.bot.edit_message_reply_markup.assert_awaited_with(chat_id=-20, message_id=7)
                await self.command(1, game)
                self.bot.get_chat_member.return_value = Obj(status="administrator")
                self.assertIn("Набор отменён", await self.press(2, button.callback_data, 7))
                self.assertEqual(self.row["state"]["status"], "cancelled")

    async def test_lobby_cancel_button_expires_at_start(self):
        await self.start_words("whoami")
        self.assertIn("устарела", await self.click(1, "cancel_lobby", 0, target=1))
        self.bot.get_chat_member.return_value = Obj(status="creator")
        self.assertIn("устарела", await self.click(2, "cancel_lobby", 0, target=1))
        self.assertEqual(self.row["state"]["status"], "playing")

    async def test_cancel_unpins_only_lobby(self):
        await self.command(1, "mafia")
        self.assertIn("устарела", await self.click(1, "cancel", 0))
        self.assertEqual(self.row["state"]["status"], "lobby")
        with patch.object(client, "game_sessions", return_value=[await client.game_session(11)]):
            self.bot.get_chat_member.return_value = Obj(status="member")
            await self.command(1, "endgame")
            self.assertFalse(GamesService.end_requests)
            self.bot.get_chat_member.return_value = Obj(status="administrator")
            await self.command(1, "endgame")
            self.assertEqual(self.bot.send_message.await_args_list[-2].args[0], 1)
            self.assertIn("другому", await self.click(2, "end", 0, 1, True, owner=1))
            await self.click(1, "end", 0, 0, True)
            self.assertEqual(self.row["state"]["status"], "lobby")
            self.assertIn("устарело", await self.click(1, "end", 0, 1, True))
            await self.command(1, "endgame")
            self.bot.get_chat_member.return_value = Obj(status="member")
            self.assertIn("администратор", await self.click(1, "end", 0, 1, True))
            self.assertEqual(self.row["state"]["status"], "lobby")
            self.bot.get_chat_member.return_value = Obj(status="creator")
            await self.command(1, "endgame")
            self.assertEqual(self.row["state"]["status"], "lobby")
            await self.click(1, "end", 0, 1, True)
        self.bot.unpin_chat_message.assert_awaited_once_with(chat_id=-20, message_id=7)
        self.assertEqual(self.row["state"]["status"], "cancelled")

    def test_restore_once(self):
        for deadline, expected in [(990, 1070), (1050, 1130), (910, 1000)]:
            s = mafia.new(1, 900)
            s["deadline"] = deadline
            games.restore(s, 920, 1000)
            games.restore(s, 920, 1000)
            self.assertEqual(s["deadline"], expected)
        s = mafia.new(1, 1)
        games.restore(s, 2, 86403)
        self.assertEqual(s["status"], "cancelled")

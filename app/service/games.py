import asyncio
import json5
from html import escape
from weakref import WeakValueDictionary

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.utils.deep_linking import create_start_link

from app.exception.games import GameError, StaleBoardError
from app.logging.base import botlog
from app.logic import bunker, mafia, spy, word_games
from app.logic.configuration import config
from app.logic.games import CONFIGS, END, WORD_GAMES, GamesLogic, now
from app.service.base import BaseService
from app.service.mutes import MafiaMutes
from app.tg.buttons.games import GamesIKB, SPY_PAGE_SIZE
from app.tg.callback.games import PrivateGameCall
from app.tg.deep.games import JoinDeep
from app.tg.text import word_games as word_text
from app.tg.text.games import GamesText
from app.validate.games import PartySession
from app.validate.tg import AnswerBody


class GamesService(BaseService):
    logic_class = GamesLogic
    ikb_class = GamesIKB
    text_class = GamesText
    locks = WeakValueDictionary()
    mutes = MafiaMutes()
    deadlines = {}
    reminders = {}
    reminder_times = {}
    last_words = {}
    end_requests = {}
    word_parties = {}
    ready = asyncio.Event()

    async def command(self, name, args):
        if not self.ready.is_set():
            raise GameError("Амон восстанавливает партии. Попробуйте через несколько секунд.")
        dm = self.chat.type == "private"
        if name == "roles":
            await self.roles()
        elif name == "settings":
            await self.settings(args=args)
        elif name == "endgame":
            await self.request_endgame()
        elif name == "score" or (name == "leave" and not dm):
            row = self.word_parties.get((self.chat.id, self.thread_id))
            if not row or self.message.sender_chat:
                raise GameError("Откройте тему «Крокодила» или «Кто я?». Другие партии — /mygames в личке.")
            if name == "leave":
                await self.change(row.id, self.logic.word_command(row.id, self.thread_id, "leave"))
            else:
                async with self.locks.setdefault(row.id, asyncio.Lock()):
                    current = self.word_parties.get((self.chat.id, self.thread_id))
                    if current and current.id == row.id:
                        await self.word_board(current)
        elif name == "start" and args.startswith("join_"):
            if not dm:
                raise GameError("Вступить можно в личном чате с Амоном.")
            sid, invite = JoinDeep.parse(args)
            await self.change(sid, self.logic.join(sid, invite))
            await self.answer([AnswerBody(text=(
                "✅ <b>Вы в игре!</b> Карточку пришлю при старте.\n🎴 Мои партии — /mygames"
            ))])
        elif name in CONFIGS:
            if dm or self.message.sender_chat:
                raise GameError(f"Отправьте /{name} от своего имени в группе.")
            row = await self.logic.create(self.thread_id, name)
            self.schedule(row)
            async with self.locks.setdefault(row.id, asyncio.Lock()):
                await self.lobby(row)
        elif name in ("leave", "mygames") or (name == "start" and args == "mygames"):
            if not dm:
                raise GameError("Откройте /mygames в личном чате с Амоном.")
            rows = [row for row in await self.logic.active()
                    if self.tg_id in row.participants]
            if not rows:
                await self.answer([AnswerBody(text=(
                    "🎭 Нет активных партий. Выберите игру в /games."
                ))])
            for row in rows:
                await self.card(row, self.tg_id)
        else:
            await self.answer([AnswerBody(text=self.text.menu, reply_markup=self.IKB.menu())])

    async def group_text(self, text):
        if not self.ready.is_set() or self.message.sender_chat or not self.user or self.user.is_bot:
            return
        row = self.word_parties.get((self.chat.id, self.thread_id))
        if row and word_games.matches(row.state, self.tg_id, text):
            await self.change(row.id, self.logic.guess(row, text))

    async def word_secret(self, call):
        async with self.locks.setdefault(call.session, asyncio.Lock()):
            row = self.word_parties.get((self.chat.id, self.thread_id))
            if (not row or row.id != call.session or row.state["status"] != "playing"
                    or row.state["phase"] != call.phase or row.state.get("board_message") != self.message.message_id):
                raise GameError("Откройте последнее табло в теме партии.")
            try:
                text = word_text.secret(row.state, self.tg_id, call.target)
            except ValueError as exc:
                raise GameError(str(exc)) from exc
            await self.callback.answer(text, show_alert=True, cache_time=0)

    async def is_admin(self, chat_id):
        member = await self.bot.get_chat_member(chat_id, self.tg_id)
        return member.status in ("creator", "administrator")

    async def word_admin(self, row, action):
        access = row.state["config"][f"{action}_access"]
        if access == "admin" or (access == "managers" and self.tg_id != row.state["creator"]):
            return await self.is_admin(row.chat_id)
        return False

    async def spy_page(self, call):
        if self.chat.type != "private" or call.tg_id != self.tg_id:
            raise GameError("Откройте свою карточку через /mygames.")
        async with self.locks.setdefault(call.session, asyncio.Lock()):
            data = await self.logic.client.game_session(call.session)
            row = PartySession.model_validate(data, from_attributes=True)
            state = row.state
            if (row.game != "spy" or state["phase"] != call.phase
                    or state["deadline"] <= now() or not spy.can_guess(state, self.tg_id)
                    or not 0 <= call.target * SPY_PAGE_SIZE < len(state["locations"])):
                raise GameError("Карточка устарела. Откройте /mygames.")
            markup = self.IKB.controls(row, private=True, page=call.target)
            try:
                await self.bot.edit_message_reply_markup(
                    chat_id=self.tg_id, message_id=self.message.message_id, reply_markup=markup,
                )
            except TelegramBadRequest as exc:
                if "not modified" not in str(exc):
                    raise
            await self.callback.answer("Выберите локацию")

    async def bunker_cards(self, call):
        async with self.locks.setdefault(call.session, asyncio.Lock()):
            row = await self.logic.client.game_session(call.session)
            state = row.state
            if (row.game != "bunker" or state["status"] in END | {"lobby"}
                    or (row.chat_id, row.thread_id) != (self.chat.id, self.thread_id)):
                raise GameError("Откройте карточки в теме текущей партии.")
            if self.tg_id != state["creator"] and str(self.tg_id) not in state["players"]:
                raise GameError("Карточки доступны участникам партии и её создателю.")
            message = state.get("cards_message")
            source = state.get("board_message") if call.action == "open" else message
            if not source or source != self.message.message_id:
                raise GameError("Откройте карточки с текущего табло.")
            if call.action == "close":
                await self.bot.delete_message(chat_id=row.chat_id, message_id=message)
                state.pop("cards_message")
                await self.logic.save(row)
                await self.callback.answer("Карточки закрыты")
                return
            if call.action not in ("open", "page"):
                raise GameError("Откройте карточки с текущего табло.")
            pages = list(self.text.bunker_cards(state))
            page = min(max(call.page, 0), len(pages) - 1)
            text = pages[page]
            if len(pages) > 1:
                text += f"\n\n📄 {page + 1} из {len(pages)}"
            body = AnswerBody(text=text, reply_markup=self.IKB.bunker_cards(row.id, page, len(pages)))
            if message:
                try:
                    await self.group(row, body.model_copy(update={"edit_message": True}), message)
                except TelegramBadRequest as exc:
                    if "not modified" in str(exc):
                        await self.callback.answer("Карточки уже актуальны")
                        return
                    if "message to edit not found" not in str(exc):
                        raise
                else:
                    await self.callback.answer("Карточки обновлены")
                    return
            [sent] = await self.group(row, body)
            state["cards_message"] = sent.message_id
            await self.logic.save(row)
            await self.callback.answer("Карточки открыты")

    async def settings(self, call=None, args="", state=None, editor_id=None):
        if self.chat.type == "private" or self.message.sender_chat:
            raise GameError("Откройте /settings от своего имени в теме партии.")
        if call and call.tg_id not in (0, self.tg_id):
            raise GameError("Откройте свой редактор через /settings.")
        row = next((row for row in await self.logic.active()
                    if (row.chat_id, row.thread_id) == (self.chat.id, self.thread_id)), None)
        if not row or row.state["status"] != "lobby" or (call and row.id != call.session):
            if state:
                await state.clear()
            raise GameError("Настройки доступны только во время набора.")
        if self.tg_id != row.state["creator"]:
            if not await self.is_admin(self.chat.id):
                if state:
                    await state.clear()
                raise GameError("Настройки доступны создателю партии и администраторам.")
        catalog = CONFIGS[row.game]
        groups = catalog.GROUPS
        group = call.group if call else next(iter(groups))
        if group not in groups:
            raise GameError("Откройте /settings ещё раз.")
        action = call.action if call else "show"
        if action == "input" and call.key not in groups[group][1]:
            raise GameError("Неизвестный параметр.")
        if action in ("input", "json_input") and call.revision != row.state.get("config_revision", 0):
            if state:
                await state.clear()
            raise GameError("Настройки изменились. Откройте /settings ещё раз.")

        if action == "close":
            await state.clear()
            await self.callback.answer()
            await self.group(row, AnswerBody(text="↩️ К набору · /settings", edit_message=True),
                             self.message.message_id)
            return

        entering = action in ("input", "json_input") and editor_id is None
        screen = action if entering or action == "json" else "show"
        if args or action.startswith("pick") or action in ("toggle", "default", "reset", "reset_all"):
            if action == "input":
                try:
                    item = groups[group][1][call.key]
                    changes = {call.key: args if isinstance(item.default_value, str) else int(args)}
                except ValueError as exc:
                    raise GameError("Введите целое число.") from exc
            else:
                try:
                    changes = json5.loads(args, allow_duplicate_keys=False) if args else {}
                except ValueError as exc:
                    raise GameError('Проверьте JSON. Пример {"lobby_seconds": 90}') from exc
            row = await self.change(row.id, self.logic.configure(row.id, self.thread_id, changes, call))
            if action == "json_input":
                screen = "json"
        if state:
            await state.clear()
        if self.callback:
            if action == "toggle":
                item = groups[group][1][call.key]
                value = item.display(catalog.config(row.state)[call.key])
                await self.callback.answer(f"{item.emodzi} {item.name} — {value}\n{item.description}")
            else:
                await self.callback.answer()
            if self.message.message_id != row.state.get("message"):
                editor_id = self.message.message_id
        key = call.key if call else ""
        body = AnswerBody(text=self.text.settings(row.state, group, screen, key),
                          reply_markup=self.IKB.settings(row, group, screen, key))
        if editor_id:
            try:
                await self.group(row, body.model_copy(update={"edit_message": True}), editor_id)
            except TelegramBadRequest as exc:
                if "not modified" not in str(exc):
                    [sent] = await self.group(row, body)
                    editor_id = sent.message_id
        else:
            [sent] = await self.group(row, body)
            editor_id = sent.message_id
        if entering:
            return editor_id

    async def roles(self):
        await self.answer([AnswerBody(text=self.text.roles, reply_markup=self.IKB.roles())])

    async def role(self, role):
        if role == "wiki_menu" or role in self.text.wiki:
            await self.callback.answer()
            text = self.text.menu if role == "wiki_menu" else self.text.wiki[role]
            markup = self.IKB.menu() if role == "wiki_menu" else self.IKB.wiki(role)
            await self.answer([AnswerBody(text=text, reply_markup=markup, edit_message=True)],
                              chat_id=self.chat.id, message_id=self.message.message_id)
        elif role == "list":
            await self.callback.answer()
            await self.roles()
        else:
            rules = None
            if self.chat.type != "private":
                row = next((row for row in await self.logic.active()
                            if (row.chat_id, row.thread_id) == (self.chat.id, self.thread_id)), None)
                if row and row.game == "mafia":
                    rules = config(row.state)
            description = self.text.role_description(role, rules) if rules else self.text.role_description(role)
            await self.callback.answer(description, show_alert=True)

    async def history(self, call):
        row = await self.logic.client.game_session(call.session)
        if (row.game not in CONFIGS or row.state["status"] != "finished"
                or (self.chat.id, self.thread_id) != (row.chat_id, row.thread_id)):
            raise GameError("Хроника доступна в исходной теме после завершения партии.")
        pages = self.text.history_pages(row.state)
        if not pages or not -1 <= call.page < len(pages):
            raise GameError("Эта страница недоступна.")
        page = max(0, call.page)
        text = f"{pages[page]}\n\n📄 {page + 1} из {len(pages)}"
        markup = self.IKB.history(row.id, page, len(pages)) if len(pages) > 1 else None
        await self.callback.answer()
        await self.group(row, AnswerBody(text=text, reply_markup=markup, edit_message=call.page >= 0),
                         self.message.message_id)

    async def private_text(self, text):
        if not self.ready.is_set():
            raise GameError("Идёт восстановление партий.")
        if not text or len(text) > 500:
            raise GameError("Напишите сообщение до 500 символов.")
        reply = self.message.reply_to_message
        if reply and reply.from_user and reply.from_user.id == self.bot.id:
            key = (self.tg_id, reply.message_id)
            if key in self.last_words:
                row = self.last_words.pop(key)
                name = escape(row.state["players"][str(self.tg_id)]["name"])
                await self.group(row, AnswerBody(text=f"🕯 <b>Последние слова · {name}</b>\n{escape(text)}"))
                await self.answer([AnswerBody(text="✅ Последние слова отправлены в группу.")])
                return
            if not reply.reply_markup and reply.text and reply.text.startswith("🕯 Последние слова"):
                raise GameError("Время для последних слов истекло или сообщение уже отправлено.")
        rows = [row for row in await self.logic.active()
                if row.game == "mafia" and mafia.chat_recipients(row.state, self.tg_id, now())]
        if reply and reply.reply_markup:
            if not reply.from_user or reply.from_user.id != self.bot.id:
                raise GameError("Ответьте на карточку роли из /mygames.")
            button = reply.reply_markup.inline_keyboard[0][0]
            try:
                call = PrivateGameCall.unpack(button.callback_data or "")
            except (TypeError, ValueError):
                raise GameError("Ответьте на карточку роли из /mygames.")
            rows = [row for row in rows if call.tg_id == self.tg_id and call.session == row.id
                    and call.phase == row.state["phase"]]
        if not rows:
            raise GameError("Сейчас чат мафии недоступен. Откройте /mygames.")
        if len(rows) > 1:
            raise GameError("Откройте /mygames и ответьте на карточку роли в нужной партии.")

        await self.mafia_chat(rows[0], text)

    async def mafia_chat(self, row, text):
        async with self.locks.setdefault(row.id, asyncio.Lock()):
            current = await self.logic.client.game_session(row.id)
            recipients = mafia.chat_recipients(current.state, self.tg_id, now())
            if not recipients or current.state["phase"] != row.state["phase"]:
                raise GameError("Эта ночь закончилась. Откройте /mygames.")
            body = AnswerBody(text=self.text.mafia_message(current.state, self.tg_id, text))
            delivered = sum(await asyncio.gather(*(self.private(uid, body) for uid in recipients)))
        if not delivered:
            raise GameError("Не удалось доставить сообщение сообщникам.")
        await self.answer([AnswerBody(text=f"✅ Доставлено · {delivered} из {len(recipients)}")])

    async def require_admin(self, chat_id):
        if not await self.is_admin(chat_id):
            raise GameError("Завершить партию может только администратор группы.")

    async def request_endgame(self):
        if self.chat.type == "private" or self.message.sender_chat:
            raise GameError("Отправьте /endgame от своего имени в теме партии.")
        word_row = self.word_parties.get((self.chat.id, self.thread_id))
        if word_row:
            admin = await self.word_admin(word_row, "end")
            await self.change(word_row.id, self.logic.word_command(word_row.id, self.thread_id, "end", admin))
            return
        await self.require_admin(self.chat.id)
        row = next((row for row in await self.logic.active()
                    if (row.chat_id, row.thread_id) == (self.chat.id, self.thread_id)), None)
        if not row:
            raise GameError("В этой теме нет активной партии.")
        text = f"🛑 <b>Завершить партию в группе «{escape(row.state['title'])}»?</b>\n\nПодтвердите в течение 30 секунд."
        try:
            [sent] = await self.answer([AnswerBody(text=text, reply_markup=self.IKB.endgame(row))],
                                       chat_id=self.tg_id)
        except TelegramAPIError:
            raise GameError("Откройте личный чат с Амоном, отправьте /start и повторите /endgame в группе.")
        key = (self.tg_id, sent.message_id)
        self.end_requests[key] = (row.id, row.chat_id)
        asyncio.get_running_loop().call_later(30, self.end_requests.pop, key, None)
        await self.answer([AnswerBody(text="📩 Подтверждение отправлено администратору в личку.")])

    async def confirm_endgame(self, call):
        if (self.chat.type != "private" or not isinstance(call, PrivateGameCall)
                or call.tg_id != self.tg_id or call.target not in (0, 1)):
            raise GameError("Откройте запрос на завершение в личке.")
        request = self.end_requests.pop((self.tg_id, self.message.message_id), None)
        if not request or request[0] != call.session:
            raise GameError("Подтверждение устарело. Повторите /endgame в группе.")
        if call.target:
            await self.require_admin(request[1])
            await self.change(call.session, self.logic.endgame(call.session, request[1]))
        await self.callback.answer("🛑 Партия завершена" if call.target else "Игра продолжается")
        await self.clear_buttons(self.chat.id, self.message.message_id)

    async def clear_buttons(self, chat_id, message_id):
        try:
            await self.bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id)
        except TelegramAPIError:
            botlog.logger.warning("Не удалось убрать кнопки", message_id=message_id)

    async def action(self, call):
        if not self.ready.is_set():
            raise GameError("Идёт восстановление партий.")
        if call.action == "end":
            return await self.confirm_endgame(call)
        if call.action == "secret":
            return await self.word_secret(call)
        if call.action == "selected" and self.chat.type == "private":
            return await self.callback.answer("🔒 Ход уже принят. Изменить или отменить его нельзя.")
        if call.action == "cancel":
            raise GameError("Кнопка устарела. Администратор может завершить игру через /endgame.")
        if call.action in ("extend", "manual"):
            if self.chat.type == "private":
                raise GameError("Используйте кнопки в теме партии.")
            row = await self.logic.client.game_session(call.session)
            if (self.chat.id, self.thread_id) != (row.chat_id, row.thread_id):
                raise GameError("Откройте исходную тему партии.")
            if self.tg_id != row.state["creator"]:
                await self.require_admin(row.chat_id)
            await self.change(call.session, self.logic.lobby_control(call, self.thread_id, self.message.message_id))
            await self.callback.answer("✅ Настройки набора обновлены")
            return
        private_ballot = call.action == "vote" and self.chat.type == "private"
        admin = False
        if call.action == "cancel_lobby" and self.chat.type != "private" and self.tg_id != call.target:
            admin = await self.is_admin(self.chat.id)
        elif call.action == "start":
            row = self.word_parties.get((self.chat.id, self.thread_id))
            if row and row.id == call.session:
                admin = await self.word_admin(row, "start")
        try:
            await self.change(call.session, self.logic.action(call, self.thread_id, self.message.message_id, admin),
                              private_vote=call if private_ballot else None)
        except StaleBoardError:
            await self.clear_buttons(self.chat.id, self.message.message_id)
            raise
        if not private_ballot:
            if call.action == "cancel_lobby":
                await self.callback.answer("🛑 Набор отменён")
            elif call.action == "confirm":
                await self.callback.answer("👍 Исключить" if call.target else "👎 Оставить")
            elif call.action == "vote":
                await self.callback.answer("🤚 Вы воздержались" if call.target == 0 else "🗳 Голос принят")
            else:
                await self.callback.answer("✅ Готово")

    @classmethod
    def schedule(cls, row):
        cls.mutes.track(row)
        if row.game in WORD_GAMES:
            topic = (row.chat_id, row.thread_id)
            current = cls.word_parties.get(topic)
            if current and (current.id, current.version) > (row.id, row.version):
                return
            if row.state["status"] in END:
                cls.word_parties.pop(topic, None)
            else:
                cls.word_parties[topic] = row
            return
        if row.state["status"] in END:
            cls.deadlines.pop(row.id, None)
            cls.reminders.pop(row.id, None)
            cls.reminder_times.pop(row.id, None)
        else:
            if row.state["status"] == "lobby" and row.state.get("manual_lobby"):
                cls.deadlines.pop(row.id, None)
                cls.reminders.pop(row.id, None)
                cls.reminder_times.pop(row.id, None)
                return
            cls.deadlines[row.id] = row.state["deadline"]
            seconds = CONFIGS[row.game].config(row.state).get("reminder_seconds", 0)
            if row.state["status"] in ("night", "day", "confirm", "vote", "reveal") and seconds:
                phase = row.state["phase"]
                if cls.reminders.get(row.id, (None, False))[0] != phase:
                    cls.reminders[row.id] = (phase, False)
                cls.reminder_times[row.id] = row.state["deadline"] - seconds
            else:
                cls.reminders.pop(row.id, None)
                cls.reminder_times.pop(row.id, None)

    async def remind(self, sid):
        async with self.locks.setdefault(sid, asyncio.Lock()):
            row = await self.logic.client.game_session(sid)
            state = row.state
            remaining = state["deadline"] - now()
            if (state["status"] not in ("night", "day", "confirm", "vote", "reveal")
                    or not 0 < remaining <= CONFIGS[row.game].config(state)["reminder_seconds"]
                    or self.reminders.get(sid) != (state["phase"], False)):
                return
            self.reminders[sid] = (state["phase"], True)
            if row.game == "bunker":
                body = AnswerBody(text=f"⏳ Бункер · До конца хода — {remaining} сек. Откройте /mygames")
                await asyncio.gather(*(self.private(uid, body) for uid in bunker.waiting_players(state)))
                return
            waiting = mafia.waiting_players(state)
            if state["status"] == "night":
                body = AnswerBody(text=f"🌙 До конца ночи — {remaining} сек. Ход — /mygames")
                await asyncio.gather(*(self.private(uid, body) for uid in waiting if mafia.targets(state, uid)))
            elif waiting:
                names = ", ".join(escape(state["players"][str(uid)]["name"]) for uid in waiting)
                await self.group(row, AnswerBody(text=f"⏳ До конца голосования — {remaining} сек.\n"
                                                       f"Ещё не голосовали — {names}"))

    async def change(self, sid, operation, restored=False, private_vote=None):
        async with self.locks.setdefault(sid, asyncio.Lock()):
            row, before = await operation
            self.schedule(row)
            if before is not None:
                await self.mutes.release(self.bot, row)
                if private_vote is not None and row.game == "mafia":
                    await self.confirm_night(row, private_vote)
                elif private_vote is not None:
                    try:
                        await self.callback.answer("🗳 Голос принят")
                    except TelegramAPIError:
                        botlog.logger.warning("Не удалось подтвердить голос", session_id=row.id)
                await self.publish(row, before, restored)
            return row

    async def confirm_night(self, row, call):
        try:
            await self.callback.answer("✅ Ход принят")
        except TelegramAPIError:
            botlog.logger.warning("Не удалось подтвердить нажатие", session_id=row.id)
        text = self.text.confirmation(row, self.tg_id, call.target)
        markup = self.IKB.controls(row, private=True) if row.state["phase"] == call.phase else None
        try:
            await self.bot.edit_message_reply_markup(
                chat_id=self.tg_id, message_id=self.message.message_id, reply_markup=markup,
            )
        except TelegramAPIError:
            botlog.logger.warning("Не удалось убрать цели", session_id=row.id)
        await self.private(self.tg_id, AnswerBody(text=text))

    async def private(self, uid, body):
        try:
            await self.answer([body], chat_id=uid)
            return True
        except TelegramAPIError:
            botlog.logger.warning("Не удалось отправить личное сообщение", tg_id=uid)
            return False

    async def card(self, row, uid):
        text, targets = self.text.card(row, uid)
        markup = self.ikb_class(uid).controls(row, targets=targets, private=True)
        await self.private(uid, AnswerBody(text=text, reply_markup=markup))

    async def farewell_prompt(self, row, uid):
        try:
            [sent] = await self.answer([AnswerBody(text=self.text.farewell(row))], chat_id=uid)
        except TelegramAPIError:
            botlog.logger.warning("Не удалось предложить последние слова", tg_id=uid)
            return
        key = (uid, sent.message_id)
        self.last_words[key] = row
        asyncio.get_running_loop().call_later(config(row.state)["farewell_seconds"], self.last_words.pop, key, None)

    async def group(self, row, body, message_id=None):
        return await self.answer([body], chat_id=row.chat_id, thread_id=row.thread_id, message_id=message_id)

    async def lobby(self, row, restored=False):
        url = None if row.game in WORD_GAMES else await JoinDeep.url(self.bot, row)
        body = AnswerBody(text=self.text.lobby(row, now()), reply_markup=self.IKB.controls(row, join_url=url))
        if row.state.get("message"):
            try:
                await self.group(row, body.model_copy(update={"edit_message": True}), row.state["message"])
                if restored:
                    await self.pin_lobby(row)
                return
            except TelegramBadRequest as exc:
                if "not modified" in str(exc):
                    return
        [sent] = await self.group(row, body)
        row.state["message"] = sent.message_id
        await self.logic.save(row)
        await self.pin_lobby(row)

    async def pin_lobby(self, row):
        try:
            await self.bot.pin_chat_message(
                chat_id=row.chat_id, message_id=row.state["message"], disable_notification=True,
            )
        except TelegramAPIError:
            botlog.logger.warning("Не удалось закрепить набор", session_id=row.id)

    async def word_board(self, row, events=()):
        state = row.state
        active = state["status"] == "playing"
        pages = list(word_text.boards(state, events))
        for page in pages[:-1]:
            await self.group(row, AnswerBody(text=page))
        markup = self.IKB.controls(row) if active else None
        [sent] = await self.group(row, AnswerBody(text=pages[-1], reply_markup=markup))
        previous = state.get("board_message")
        if active:
            state["board_message"] = sent.message_id
            self.schedule(await self.logic.save(row))
        if previous and previous != sent.message_id:
            await self.clear_buttons(row.chat_id, previous)

    async def board(self, row, closed=None):
        state = row.state
        duration = max(0, state["deadline"] - now())
        text = self.text.board(state, duration, closed)
        targets = row.players if state["status"] == "day" else []
        if closed:
            markup = None
        elif row.game in ("bunker", "spy"):
            url = await create_start_link(self.bot, "mygames")
            markup = self.IKB.controls(row, private_url=url)
        else:
            controls = self.IKB.controls(row, targets=targets)
            markup = self.IKB.private_chat((await self.bot.me()).username, controls)
        message = state.get("board_message")
        if not closed and state.get("board_phase") != state["phase"]:
            message = None
        if message:
            try:
                await self.group(row, AnswerBody(text=text, reply_markup=markup, edit_message=True), message)
                return
            except TelegramBadRequest as exc:
                if "not modified" in str(exc):
                    return
            except TelegramAPIError:
                botlog.logger.warning("Не удалось обновить табло", session_id=row.id)
                return
        if not closed:
            [sent] = await self.group(row, AnswerBody(text=text, reply_markup=markup))
            state["board_message"] = sent.message_id
            state["board_phase"] = state["phase"]
            await self.logic.save(row)
            if message and message != sent.message_id:
                await self.clear_buttons(row.chat_id, message)

    async def bunker_phase(self, row, before, restored):
        state = row.state
        changed = state.get("board_phase") != state["phase"]
        if (changed or state["status"] in END) and state.get("board_message"):
            results = state["results"]
            if before == "vote" and results and results[-1]["phase"] == state["board_phase"]:
                await self.board(row, closed="vote")
            else:
                await self.clear_buttons(row.chat_id, state["board_message"])
        if state["status"] in END:
            if state.get("cards_message"):
                await self.clear_buttons(row.chat_id, state["cards_message"])
            return
        await self.board(row)
        recipients = set(state.get("card_updates", []))
        if restored or before == "lobby":
            recipients.update(row.participants)
        elif changed:
            if state["status"] == "discussion" and state["config"]["specials"]:
                recipients.update(row.players)
            elif state["status"] == "reveal" or (
                state["status"] == "vote" and state["config"]["secret_vote"]
            ):
                recipients.update(bunker.waiting_players(state))
        await asyncio.gather(*(self.card(row, uid) for uid in recipients.intersection(row.participants)))

    async def publish(self, row, before, restored):
        state = row.state
        status = state["status"]
        if before == "lobby" and status != "lobby" and state.get("message"):
            try:
                await self.bot.unpin_chat_message(chat_id=row.chat_id, message_id=state["message"])
            except TelegramAPIError:
                botlog.logger.warning("Не удалось открепить набор", session_id=row.id)
            await self.clear_buttons(row.chat_id, state["message"])
        public = []
        for event in state["events"]:
            text = escape(event["text"])
            if event["to"] is None:
                public.append(text)
            else:
                await self.private(event["to"], AnswerBody(text=f"<b>{escape(state['title'])}</b>\n{text}"))
        if row.game in WORD_GAMES and status != "lobby":
            await self.word_board(row, public)
            return
        batch = []
        for line in public:
            if batch and sum(map(len, batch)) + len(batch) + len(line) > 4000:
                await self.group(row, AnswerBody(text="\n".join(batch)))
                batch.clear()
            batch.append(line)
        if batch:
            await self.group(row, AnswerBody(text="\n".join(batch)))
        if row.game == "spy" and status != "lobby":
            if state.get("board_message") and (status in END or state.get("board_phase") != state["phase"]):
                await self.clear_buttons(row.chat_id, state["board_message"])
            if status not in END:
                await self.board(row)
                if restored or before == "lobby":
                    await asyncio.gather(*(self.card(row, uid) for uid in row.participants))
                elif before != status and spy.can_guess(state, state["spy"]):
                    await self.card(row, state["spy"])
                return
        if row.game == "bunker" and status != "lobby":
            await self.bunker_phase(row, before, restored)
            if status != "finished":
                return
        if before in ("day", "confirm") and status != before:
            if state.get("board_message"):
                await self.board(row, closed=before)
                state.pop("board_message")
        if before == "night" and status in ("discussion", "finished"):
            await self.group(row, AnswerBody(text=self.text.night_summary(state)))
        if status == "finished":
            markup = self.IKB.history(row.id) if state.get("history") else None
            await self.group(row, AnswerBody(text=self.text.results(state), reply_markup=markup))
        elif status == "lobby":
            await self.lobby(row, restored)
        elif status in ("day", "confirm"):
            await self.board(row)
        elif status not in END and (before != status or restored):
            duration = max(0, state["deadline"] - now())
            if status == "night":
                text = self.text.night_summary(state, duration)
            else:
                text = self.text.phase(status, duration)
            markup = self.IKB.private_chat((await self.bot.me()).username)
            await self.group(row, AnswerBody(text=text, reply_markup=markup))
            if status == "night":
                await asyncio.gather(*(self.card(row, uid) for uid in row.players
                                       if before == "lobby" or restored or mafia.targets(state, uid)))

        await asyncio.gather(*(self.farewell_prompt(row, event["last_words"])
                               for event in state["events"] if "last_words" in event))

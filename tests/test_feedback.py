import sqlite3
import time
import unittest
from unittest.mock import AsyncMock, MagicMock

from telegram import (
    Chat,
    ForceReply,
    Message,
    PhotoSize,
    Update,
    User,
)
from telegram.ext import ApplicationHandlerStop

import bookclub.config as cfg
import bookclub_bot as bot
from bookclub.feedback import ANONYMOUS, NAMED, PROMPTS
from bookclub.handlers.feedback import (
    cache_feedback_bot_id,
    cmd_feedback,
    feedback_message_handler,
    feedback_mode_callback,
)

_BOT_ID = 876543210
_ADMIN_ID = 345678901
_SENDER_ID = 234567890


class FeedbackTestCase(unittest.IsolatedAsyncioTestCase):
    DB_FILE = "test_feedback.db"

    def setUp(self) -> None:
        cfg.DB_PATH = self.DB_FILE
        bot.DB_PATH = self.DB_FILE
        bot.init_db()
        with sqlite3.connect(self.DB_FILE) as conn:
            conn.execute("DELETE FROM feedback_messages")
        self._orig_admins = cfg.ADMIN_IDS
        cfg.ADMIN_IDS = [_ADMIN_ID]
        cache_feedback_bot_id(_BOT_ID)
        self._message_id_counter = 10

        self.ctx = MagicMock()
        self.ctx.bot = AsyncMock()

    def tearDown(self) -> None:
        cfg.ADMIN_IDS = self._orig_admins

    def _private_update(self, message: Message) -> Update:
        update = MagicMock(spec=Update)
        update.effective_message = message
        update.effective_user = message.from_user
        update.effective_chat = message.chat
        update.callback_query = None
        return update

    def _message(
        self, text: str = "", *, reply_to: Message | None = None, photo: bool = False
    ) -> Message:
        message = MagicMock(spec=Message)
        self._message_id_counter += 1
        message.message_id = self._message_id_counter
        message.chat = Chat(id=_SENDER_ID, type="private")
        message.from_user = User(id=_SENDER_ID, first_name="Sender", is_bot=False)
        message.text = text if not photo else None
        message.caption = None
        message.photo = (
            [
                PhotoSize(
                    file_id="photo-file",
                    file_unique_id="photo-unique",
                    width=100,
                    height=100,
                )
            ]
            if photo
            else None
        )
        message.media_group_id = None
        message.reply_to_message = reply_to
        return message

    async def test_cmd_feedback_shows_mode_choice(self) -> None:
        message = self._message()
        message.reply_text = AsyncMock()
        update = self._private_update(message)
        await cmd_feedback(update, self.ctx)
        text = message.reply_text.call_args.args[0]
        assert "администратор не сможет вам ответить" in text

    async def test_named_feedback_delivered_to_admin(self) -> None:
        prompt = self._message(PROMPTS[NAMED])
        prompt.from_user = User(id=_BOT_ID, first_name="Bot", is_bot=True)
        body = "Можно добавить примеры?"
        update = self._private_update(
            self._message(body, reply_to=prompt),
        )
        with self.assertRaises(ApplicationHandlerStop):
            await feedback_message_handler(update, self.ctx)
        admin_call = self.ctx.bot.send_message.call_args_list[0]
        assert admin_call.args[0] == _ADMIN_ID
        assert "Sender" in admin_call.args[1]
        assert body in admin_call.args[1]
        confirm = self.ctx.bot.send_message.call_args_list[-1]
        assert "отправлено администратору" in confirm.args[1]

    async def test_anonymous_feedback_hides_sender(self) -> None:
        prompt = self._message(PROMPTS[ANONYMOUS])
        prompt.from_user = User(id=_BOT_ID, first_name="Bot", is_bot=True)
        update = self._private_update(
            self._message("секрет", reply_to=prompt),
        )
        with self.assertRaises(ApplicationHandlerStop):
            await feedback_message_handler(update, self.ctx)
        admin_text = self.ctx.bot.send_message.call_args_list[0].args[1]
        assert admin_text.startswith("Анонимный отзыв")
        assert "Sender" not in admin_text

    async def test_mode_callback_prompts_with_force_reply(self) -> None:
        query = MagicMock()
        query.data = NAMED
        query.message = self._message()
        query.message.reply_text = AsyncMock()
        query.answer = AsyncMock()
        update = MagicMock(spec=Update)
        update.callback_query = query
        await feedback_mode_callback(update, self.ctx)
        query.message.reply_text.assert_awaited_once()
        kwargs = query.message.reply_text.call_args.kwargs
        assert isinstance(kwargs["reply_markup"], ForceReply)

    async def test_rate_limit_blocks_excess_messages(self) -> None:
        from bookclub.db import db_feedback_reserve

        base = time.time()
        for index in range(10):
            allowed, _ = db_feedback_reserve(_SENDER_ID, [1000 + index], base)
            assert allowed
        allowed, retry_at = db_feedback_reserve(_SENDER_ID, [2000], base)
        assert not allowed
        assert retry_at is not None


if __name__ == "__main__":
    unittest.main()

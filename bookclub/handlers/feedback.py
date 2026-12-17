from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from telegram import (
    Bot,
    ForceReply,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
    Update,
    User,
)
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import bookclub.config as config
from bookclub.db import db_feedback_reserve
from bookclub.feedback import (
    ANONYMOUS,
    CHOOSE_MODE_TEXT,
    NAMED,
    PROMPTS,
    message_replies_to_feedback_prompt,
    mode_for_prompt,
)
from bookclub.logging_setup import logger

_BOT_USER_ID: int | None = None


def cache_feedback_bot_id(bot_user_id: int) -> None:
    global _BOT_USER_ID
    _BOT_USER_ID = bot_user_id


_FEEDBACK_ALBUM_BUFFERS_KEY = "_feedback_album_buffers"
_FEEDBACK_ALBUM_DELAY_SECONDS = 1.0


class _FeedbackReplyFilter(filters.MessageFilter):
    def __init__(self, bot_id_getter: Callable[[], int | None]):
        super().__init__(name="FeedbackReplyFilter")
        self._bot_id_getter = bot_id_getter

    def filter(self, message: Message) -> bool:
        bot_id = self._bot_id_getter()
        return bot_id is not None and message_replies_to_feedback_prompt(
            message, bot_id
        )


class _FeedbackAlbumPhotoFilter(filters.MessageFilter):
    def filter(self, message: Message) -> bool:
        return message.media_group_id is not None


def _admin_chat_id() -> int | None:
    return config.ADMIN_IDS[0] if config.ADMIN_IDS else None


def _feedback_header(sender: User, anonymous: bool, edited: bool) -> str:
    if anonymous:
        return "Изменённый анонимный отзыв" if edited else "Анонимный отзыв"
    username = f" (@{sender.username})" if sender.username else ""
    label = "Изменённый отзыв" if edited else "Отзыв"
    return f"{label} от {sender.full_name}{username} • Telegram ID {sender.id}"


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le"))


async def _send_rate_limit_message(
    chat_id: int, retry_at: float | None, bot: Bot
) -> None:
    when = (
        datetime.fromtimestamp(retry_at, ZoneInfo("Europe/Zurich")).strftime(
            "%d.%m.%Y %H:%M"
        )
        if retry_at is not None
        else "через некоторое время"
    )
    await bot.send_message(
        chat_id,
        "Достигнут лимит: не больше 10 сообщений за 60 минут. "
        f"Попробуйте снова после {when} по времени Цюриха.",
    )


async def _choose_mode(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None:
        return
    await message.reply_text(
        CHOOSE_MODE_TEXT,
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Отправить с именем", callback_data=NAMED)],
                [
                    InlineKeyboardButton(
                        text="Отправить анонимно", callback_data=ANONYMOUS
                    )
                ],
            ]
        ),
    )


async def cmd_feedback(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_chat is None or update.effective_chat.type != "private":
        return
    await _choose_mode(update, ctx)


async def feedback_mode_callback(
    update: Update, ctx: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    if query is None or query.data not in PROMPTS:
        return
    message = query.message
    if not isinstance(message, Message):
        return
    await query.answer()
    await message.reply_text(PROMPTS[query.data], reply_markup=ForceReply())


async def _prompt_again(chat_id: int, prompt_text: str, bot: Bot) -> None:
    await bot.send_message(chat_id, prompt_text, reply_markup=ForceReply())


async def feedback_reply_handler(
    update: Update, ctx: ContextTypes.DEFAULT_TYPE, *, edited: bool
) -> None:
    message = update.effective_message
    user = update.effective_user
    if message is None or user is None or user.is_bot:
        return
    prompt = message.reply_to_message
    if prompt is None or prompt.text is None:
        return
    mode = mode_for_prompt(prompt.text)
    if mode is None:
        return
    text = (message.text or message.caption or "").strip()
    if not edited and text.startswith("/"):
        return
    if not text and not message.photo:
        await _prompt_again(message.chat.id, prompt.text, ctx.bot)
        return
    if message.media_group_id is not None:
        return

    allowed, retry_at = db_feedback_reserve(user.id, [message.message_id], time.time())
    if not allowed:
        await _send_rate_limit_message(message.chat.id, retry_at, ctx.bot)
        raise ApplicationHandlerStop

    photo_file_id = (
        max(message.photo, key=lambda photo: photo.width).file_id
        if message.photo
        else None
    )
    await _deliver_feedback(
        ctx.bot,
        message.chat.id,
        user,
        message_text=message.text or message.caption or "",
        anonymous=mode == ANONYMOUS,
        edited=edited,
        photo_file_id=photo_file_id,
    )
    raise ApplicationHandlerStop


async def feedback_message_handler(
    update: Update, ctx: ContextTypes.DEFAULT_TYPE
) -> None:
    await feedback_reply_handler(update, ctx, edited=False)


async def feedback_edited_handler(
    update: Update, ctx: ContextTypes.DEFAULT_TYPE
) -> None:
    await feedback_reply_handler(update, ctx, edited=True)


async def _deliver_feedback(
    bot: Bot,
    sender_chat_id: int,
    sender: User,
    *,
    message_text: str,
    anonymous: bool,
    edited: bool,
    photo_file_id: str | None,
) -> None:
    admin_id = _admin_chat_id()
    if admin_id is None:
        logger.warning("Cannot deliver feedback: ADMIN_IDS is not set")
        await bot.send_message(
            sender_chat_id,
            "Не удалось отправить отзыв. Попробуйте ещё раз через /feedback.",
        )
        return

    header = _feedback_header(sender, anonymous, edited)
    feedback = f"{header}\n\n{message_text}" if message_text else header
    try:
        if photo_file_id is not None:
            if _utf16_len(feedback) > 1024 * 2:
                await bot.send_message(admin_id, feedback)
                await bot.send_photo(admin_id, photo_file_id)
            else:
                await bot.send_photo(admin_id, photo_file_id, caption=feedback)
        else:
            if _utf16_len(feedback) > 4096 * 2:
                await bot.send_message(admin_id, header)
                feedback = message_text
            await bot.send_message(admin_id, feedback)
    except TelegramError:
        logger.warning("Could not deliver feedback to the bot admin")
        await bot.send_message(
            sender_chat_id,
            "Не удалось отправить отзыв. Попробуйте ещё раз через /feedback.",
        )
        return
    await bot.send_message(sender_chat_id, "Ваше сообщение отправлено администратору.")


async def feedback_album_collector(
    update: Update, ctx: ContextTypes.DEFAULT_TYPE
) -> None:
    message = update.effective_message
    if message is None or message.media_group_id is None:
        return
    key = (message.chat.id, message.media_group_id)
    buffers: dict[tuple[int, str], list[Message]] = ctx.application.bot_data.setdefault(
        _FEEDBACK_ALBUM_BUFFERS_KEY, {}
    )
    album = buffers.setdefault(key, [])
    if not any(existing.message_id == message.message_id for existing in album):
        album.append(message)
    album.sort(key=lambda item: item.message_id)

    job_name = f"feedback_album:{key[0]}:{key[1]}"
    job_queue = ctx.application.job_queue
    if job_queue is None:
        await _finalize_feedback_album(ctx.application, key)
        return
    for job in job_queue.get_jobs_by_name(job_name):
        job.schedule_removal()
    job_queue.run_once(
        _feedback_album_job,
        when=_FEEDBACK_ALBUM_DELAY_SECONDS,
        data={"key": key},
        name=job_name,
    )


async def _feedback_album_job(ctx: ContextTypes.DEFAULT_TYPE) -> None:
    job = ctx.job
    if job is None:
        return
    data = job.data
    if not isinstance(data, dict):
        return
    key = data.get("key")
    if not isinstance(key, tuple) or len(key) != 2:
        return
    await _finalize_feedback_album(ctx.application, key)


async def _finalize_feedback_album(
    application: Application, key: tuple[int, str]
) -> None:
    buffers: dict[tuple[int, str], list[Message]] = application.bot_data.get(
        _FEEDBACK_ALBUM_BUFFERS_KEY, {}
    )
    messages = buffers.pop(key, [])
    if not messages:
        return
    chat_id = messages[0].chat.id
    if len(messages) > 3:
        await application.bot.send_message(
            chat_id, "В одном отзыве можно отправить не больше 3 фото."
        )
        return
    if any(message.photo is None for message in messages):
        await application.bot.send_message(
            chat_id, "В отзыве можно отправить только фотоальбомы."
        )
        return
    sender = messages[0].from_user
    prompt = messages[0].reply_to_message
    mode = mode_for_prompt(prompt.text) if prompt is not None else None
    if sender is None or prompt is None or mode is None:
        return
    if any(
        message.from_user is None
        or message.from_user.id != sender.id
        or message.reply_to_message is None
        or message.reply_to_message.text != prompt.text
        for message in messages
    ):
        return

    allowed, retry_at = db_feedback_reserve(
        sender.id, [message.message_id for message in messages], time.time()
    )
    if not allowed:
        await _send_rate_limit_message(chat_id, retry_at, application.bot)
        return

    caption = next((message.caption for message in messages if message.caption), "")
    anonymous = mode == ANONYMOUS
    admin_id = _admin_chat_id()
    if admin_id is None:
        logger.warning("Cannot deliver feedback album: ADMIN_IDS is not set")
        await application.bot.send_message(
            chat_id,
            "Не удалось отправить отзыв. Попробуйте ещё раз через /feedback.",
        )
        return

    if len(messages) == 1:
        await _deliver_feedback(
            application.bot,
            chat_id,
            sender,
            message_text=caption,
            anonymous=anonymous,
            edited=False,
            photo_file_id=max(
                messages[0].photo or [], key=lambda photo: photo.width
            ).file_id,
        )
        return

    header = _feedback_header(sender, anonymous, edited=False)
    caption_text = f"{header}\n\n{caption}" if caption else header
    caption_too_long = _utf16_len(caption_text) > 1024 * 2
    media = [
        InputMediaPhoto(
            media=max(message.photo or [], key=lambda photo: photo.width).file_id,
            caption=(
                (caption_text if not caption_too_long else None) if index == 0 else None
            ),
        )
        for index, message in enumerate(messages)
    ]
    try:
        if caption_too_long:
            await application.bot.send_message(
                admin_id, f"{header}\n\n{caption}" if caption else header
            )
        await application.bot.send_media_group(admin_id, media)
    except TelegramError:
        logger.warning("Could not deliver feedback to the bot admin")
        await application.bot.send_message(
            chat_id,
            "Не удалось отправить отзыв. Попробуйте ещё раз через /feedback.",
        )
        return
    await application.bot.send_message(
        chat_id, "Ваше сообщение отправлено администратору."
    )


def register_feedback_handlers(app: Application) -> None:
    def bot_id() -> int | None:
        return _BOT_USER_ID

    private = filters.ChatType.PRIVATE
    reply_filter = _FeedbackReplyFilter(bot_id)

    app.add_handler(
        CallbackQueryHandler(
            feedback_mode_callback, pattern=rf"^({NAMED}|{ANONYMOUS})$"
        ),
        group=-1,
    )
    app.add_handler(CommandHandler("feedback", cmd_feedback, filters=private), group=-1)
    album_photo = _FeedbackAlbumPhotoFilter()
    app.add_handler(
        MessageHandler(
            private & reply_filter & filters.PHOTO & album_photo,
            feedback_album_collector,
        ),
        group=-1,
    )
    app.add_handler(
        MessageHandler(
            private & reply_filter & filters.UpdateType.MESSAGE,
            feedback_message_handler,
        ),
        group=-1,
    )
    app.add_handler(
        MessageHandler(
            private & reply_filter & filters.UpdateType.EDITED_MESSAGE,
            feedback_edited_handler,
        ),
        group=-1,
    )

"""Recognize feedback prompts and callback modes (mirrors welcome_bot_app.feedback)."""

from __future__ import annotations

from telegram import Message

COMMAND = "/feedback"
NAMED = "feedback:named"
ANONYMOUS = "feedback:anonymous"

_REPLY_INSTRUCTIONS = (
    "Ответьте текстом или отправьте фото. Можно отправить альбом до 3 фото; "
    "текст добавьте в подпись."
)

PROMPTS = {
    NAMED: (
        f"{_REPLY_INSTRUCTIONS} Администратор получит ваше сообщение и данные "
        "вашего профиля Telegram."
    ),
    ANONYMOUS: (
        f"{_REPLY_INSTRUCTIONS} Администратор получит содержимое сообщения "
        "без данных вашего профиля."
    ),
}
_PROMPT_MODES = {text: mode for mode, text in PROMPTS.items()}
_PROMPT_MODES.update(
    {
        "Ответьте на это сообщение с вопросом или предложением. Администратор получит ваш текст и данные вашего профиля Telegram.": NAMED,
        "Ответьте на это сообщение с вопросом или предложением. Администратор получит только ваш текст.": ANONYMOUS,
    }
)

CHOOSE_MODE_TEXT = (
    "Как отправить вопрос или предложение администратору?\n\n"
    "Если вы отправите сообщение анонимно, администратор не сможет вам ответить."
)


def mode_for_prompt(text: object) -> str | None:
    return _PROMPT_MODES.get(text) if isinstance(text, str) else None


def message_replies_to_feedback_prompt(message: Message, bot_id: int) -> bool:
    if message.chat.type != "private":
        return False
    prompt = message.reply_to_message
    if prompt is None or prompt.from_user is None:
        return False
    if prompt.from_user.id != bot_id:
        return False
    return mode_for_prompt(prompt.text) is not None

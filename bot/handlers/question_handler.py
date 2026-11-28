import logging
import re

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes, ConversationHandler

from bot.config import BOT_ADMIN_ID
from bot.config.states import (
    ADMIN_DIALOG,
    ADMIN_DIALOG_LIST,
    QUESTION,
)
from bot.db.database import (
    add_dialog_message,
    count_dialogs,
    count_dialog_messages,
    get_dialog_messages,
    get_dialog_sender_id,
    get_dialogs,
    get_or_create_dialog,
    format_dialog_sender,
    get_question,
    mark_dialog_questions_answered,
    save_question,
    save_dialog_sender_profile,
    set_question_status,
)


logger = logging.getLogger(__name__)
MAX_QUESTION_LENGTH = 3500
DIALOGS_PAGE_SIZE = 20
DIALOG_MESSAGES_PAGE_SIZE = 10
DIALOG_MESSAGE_PREVIEW_LENGTH = 280
QUESTION_BUTTON = InlineKeyboardMarkup(
    [[InlineKeyboardButton("✉️ Анонимный вопрос", callback_data="ask_anonymous")]]
)
QUESTION_EXIT_BUTTON = InlineKeyboardMarkup(
    [[InlineKeyboardButton("🚪 Выйти в главное меню", callback_data="exit_question")]]
)
QUESTION_MENU_TEXT_KEY = "question_menu_text"
DIALOG_ENTRY_NOTICE_KEY = "admin_dialog_entry_notice"

# Проверка текста перед отправкой
_PROFANITY = re.compile(
    r"(?<![а-яё])(?:ху[йеяию][а-яё]*|пизд[а-яё]*|еб[а-яё]*|"
    r"бля[дт][а-яё]*|су[чк][а-яё]*|муда[кч][а-яё]*|"
    r"пид[оа]р[а-яё]*|"
    r"нахуй|нахуя|похуй|оху[йеяию][а-яё]*)",
    re.IGNORECASE,
)
_DIRECT_INSULT = re.compile(
    r"\b(?:ты|тебя|тебе|тобой|твой|твоя|твоё|твою)\s+"
    r"(?:урод[а-яё]*|идиот[а-яё]*|дебил[а-яё]*|"
    r"туп(?:ой|ая|ое|ые|ица)|ничтожество|мразь|гнида|чмо|"
    r"коз[её]л[а-яё]*|придур[а-яё]*|мерзк[а-яё]*|"
    r"отвратительн[а-яё]*|омерзительн[а-яё]*)\b|"
    r"\bненавижу\s+тебя\b|\bжелаю\s+тебе\s+смерти\b",
    re.IGNORECASE,
)


def moderation_reason(text: str) -> str | None:
    if _PROFANITY.search(text):
        return "в тексте обнаружена нецензурная лексика"
    if _DIRECT_INSULT.search(text):
        return "в тексте обнаружено прямое оскорбление"
    return None


async def _delete_dialog_entry_notice(
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    notice = context.user_data.pop(DIALOG_ENTRY_NOTICE_KEY, None)
    if not isinstance(notice, dict):
        return

    chat_id = notice.get("chat_id")
    message_id = notice.get("message_id")
    if not isinstance(chat_id, int) or not isinstance(message_id, int):
        return

    try:
        await context.bot.delete_message(
            chat_id=chat_id,
            message_id=message_id,
        )
    except TelegramError:
        logger.warning(
            "Could not delete previous admin dialog entry notice",
            exc_info=True,
        )


# отправка анонимных вопросов
async def begin_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    if BOT_ADMIN_ID is not None and query.from_user.id == BOT_ADMIN_ID:
        await query.edit_message_text(
            "Администратор не может отправлять анонимные вопросы. "
            "Чтобы отвечать, открой список командой /dialogs."
        )
        return ConversationHandler.END

    context.user_data[QUESTION_MENU_TEXT_KEY] = query.message.text or "Главное меню"
    await query.edit_message_text(
        "Напиши сообщение — я передам его анонимно.",
        reply_markup=QUESTION_EXIT_BUTTON,
    )
    return QUESTION


async def exit_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    menu_text = context.user_data.pop(QUESTION_MENU_TEXT_KEY, "Главное меню")
    await query.edit_message_text(
        menu_text,
        reply_markup=QUESTION_BUTTON,
    )
    return ConversationHandler.END


async def submit_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    message = update.effective_message
    if BOT_ADMIN_ID is not None and update.effective_user.id == BOT_ADMIN_ID:
        await message.reply_text(
            "Администратор не может отправлять анонимные вопросы. "
            "Чтобы отвечать, открой список командой /dialogs."
        )
        return ConversationHandler.END

    text = message.text.strip()
    if not text:
        await message.reply_text(
            "Ваше сообщение не может быть отправлено: текст пустой."
        )
        return QUESTION

    reason = moderation_reason(text)
    if reason:
        await message.reply_text(f"Ваше сообщение не может быть отправлено: {reason}.")
        return QUESTION

    if len(text) > MAX_QUESTION_LENGTH:
        await message.reply_text(
            f"Ваше сообщение не может быть отправлено: "
            f"длина превышает {MAX_QUESTION_LENGTH} символов."
        )
        return QUESTION

    if BOT_ADMIN_ID is None:
        await message.reply_text("Сейчас анонимные вопросы временно недоступны.")
        logger.error("Cannot deliver anonymous question: BOT_ADMIN_ID is not set")
        return ConversationHandler.END

    question_id = save_question(update.effective_user.id, text)
    save_dialog_sender_profile(
        update.effective_user.id,
        update.effective_user.username,
        update.effective_user.first_name,
    )
    dialog_id = get_or_create_dialog(update.effective_user.id)
    sender_label = format_dialog_sender(update.effective_user.id)
    try:
        await context.bot.send_message(
            chat_id=BOT_ADMIN_ID,
            text=(
                f"Новое сообщение в анонимном диалоге №{dialog_id} "
                f"(вопрос №{question_id})\n"
                f"Отправитель: {sender_label}\n\n{text}"
            ),
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            f"Открыть диалог №{dialog_id}",
                            callback_data=f"open_dialog_{dialog_id}",
                        )
                    ]
                ]
            ),
        )
    except TelegramError:
        set_question_status(question_id, "delivery_failed")
        logger.exception("Could not deliver anonymous question %s", question_id)
        await message.reply_text("Не удалось отправить вопрос. Попробуй позже.")
        return ConversationHandler.END

    add_dialog_message(
        dialog_id,
        "user",
        text,
        source_question_id=question_id,
    )
    return QUESTION


# список и просмотр диалогов
async def show_dialogs(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    if query:
        await query.answer()

    await _delete_dialog_entry_notice(context)
    user = update.effective_user
    if BOT_ADMIN_ID is None or user.id != BOT_ADMIN_ID:
        text = "Команда доступна только администратору бота."
        if query:
            await query.edit_message_text(text)
        else:
            await update.effective_message.reply_text(text)
        return ConversationHandler.END

    context.user_data.pop("active_dialog_id", None)
    offset = 0
    if query and query.data.startswith("dialogs_page_"):
        offset = int(query.data.removeprefix("dialogs_page_"))

    total = count_dialogs(exclude_sender_id=BOT_ADMIN_ID)
    dialogs = get_dialogs(
        exclude_sender_id=BOT_ADMIN_ID,
        limit=DIALOGS_PAGE_SIZE,
        offset=offset,
    )
    if not dialogs:
        text = "Анонимных диалогов пока нет."
        if query:
            await query.edit_message_text(text)
        else:
            await update.effective_message.reply_text(text)
        return ADMIN_DIALOG_LIST

    buttons = [
        [
            InlineKeyboardButton(
                f"Диалог №{dialog_id} · "
                f"{format_dialog_sender(get_dialog_sender_id(dialog_id) or 0)} "
                f"· {message_count} сообщ.",
                callback_data=f"open_dialog_{dialog_id}",
            )
        ]
        for dialog_id, message_count in dialogs
    ]
    navigation = []
    if offset > 0:
        navigation.append(
            InlineKeyboardButton(
                "← Новее",
                callback_data=f"dialogs_page_{max(0, offset - DIALOGS_PAGE_SIZE)}",
            )
        )
    if offset + DIALOGS_PAGE_SIZE < total:
        navigation.append(
            InlineKeyboardButton(
                "Старее →",
                callback_data=f"dialogs_page_{offset + DIALOGS_PAGE_SIZE}",
            )
        )
    if navigation:
        buttons.append(navigation)

    page = offset // DIALOGS_PAGE_SIZE + 1
    page_count = max(1, (total + DIALOGS_PAGE_SIZE - 1) // DIALOGS_PAGE_SIZE)
    text = f"Анонимные диалоги — страница {page}/{page_count}.\nВыбери диалог:"
    markup = InlineKeyboardMarkup(buttons)
    if query:
        await query.edit_message_text(text, reply_markup=markup)
    else:
        await update.effective_message.reply_text(text, reply_markup=markup)
    return ADMIN_DIALOG_LIST


async def open_dialog(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    if BOT_ADMIN_ID is None or user.id != BOT_ADMIN_ID:
        await query.edit_message_text("Команда доступна только администратору бота.")
        return ConversationHandler.END

    dialog_data = query.data.removeprefix("open_dialog_")
    dialog_id_text, _, offset_text = dialog_data.partition("_page_")
    dialog_id = int(dialog_id_text)
    offset = int(offset_text) if offset_text else 0
    sender_id = get_dialog_sender_id(dialog_id)
    if sender_id is None or sender_id == BOT_ADMIN_ID:
        await query.edit_message_text("Этот диалог не найден.")
        return ADMIN_DIALOG_LIST
    sender_label = format_dialog_sender(sender_id)

    is_new_dialog = context.user_data.get("active_dialog_id") != dialog_id
    if is_new_dialog:
        await _delete_dialog_entry_notice(context)
    context.user_data["active_dialog_id"] = dialog_id
    total_messages = count_dialog_messages(dialog_id)
    messages = get_dialog_messages(
        dialog_id,
        limit=DIALOG_MESSAGES_PAGE_SIZE,
        offset=offset,
    )
    first_message = max(1, total_messages - offset - len(messages) + 1)
    last_message = total_messages - offset
    lines = [
        f"Анонимный диалог №{dialog_id} "
        f"— {sender_label}\n"
        f"Сообщения {first_message}–{last_message} из {total_messages}"
    ]
    for sender_role, text, created_at in messages:
        label = "Автор" if sender_role == "user" else "Ты"
        preview = text
        if len(preview) > DIALOG_MESSAGE_PREVIEW_LENGTH:
            preview = preview[: DIALOG_MESSAGE_PREVIEW_LENGTH - 3] + "..."
        lines.append(f"\n{label} · {created_at}\n{preview}")

    buttons = []
    navigation = []
    if offset > 0:
        navigation.append(
            InlineKeyboardButton(
                "Новее →",
                callback_data=(
                    f"open_dialog_{dialog_id}_page_{offset - DIALOG_MESSAGES_PAGE_SIZE}"
                ),
            )
        )
    if offset + DIALOG_MESSAGES_PAGE_SIZE < total_messages:
        navigation.append(
            InlineKeyboardButton(
                "← Старее",
                callback_data=(
                    f"open_dialog_{dialog_id}_page_{offset + DIALOG_MESSAGES_PAGE_SIZE}"
                ),
            )
        )
    if navigation:
        buttons.append(navigation)
    buttons.append(
        [InlineKeyboardButton("← К списку диалогов", callback_data="dialogs")]
    )
    await query.edit_message_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(buttons),
    )
    if is_new_dialog:
        notice = await query.message.reply_text(
            f"Ты в диалоге №{dialog_id}. Напиши сообщение для автора "
            f"{sender_label}. "
            "или используй /dialogs, чтобы выбрать другой."
        )
        context.user_data[DIALOG_ENTRY_NOTICE_KEY] = {
            "chat_id": notice.chat_id,
            "message_id": notice.message_id,
        }
    return ADMIN_DIALOG


# отправка ответов администратора
async def send_dialog_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    message = update.effective_message
    user = update.effective_user
    if BOT_ADMIN_ID is None or user.id != BOT_ADMIN_ID:
        await message.reply_text("Команда доступна только администратору бота.")
        return ConversationHandler.END

    dialog_id = context.user_data.get("active_dialog_id")
    if not isinstance(dialog_id, int):
        await message.reply_text("Сначала выбери диалог командой /dialogs.")
        return ADMIN_DIALOG_LIST

    sender_id = get_dialog_sender_id(dialog_id)
    if sender_id is None or sender_id == BOT_ADMIN_ID:
        await message.reply_text("Этот диалог не найден.")
        return ADMIN_DIALOG_LIST

    text = message.text.strip()
    if not text:
        await message.reply_text("Сообщение пустое.")
        return ADMIN_DIALOG
    if len(text) > MAX_QUESTION_LENGTH:
        await message.reply_text(
            f"Сообщение слишком длинное (максимум {MAX_QUESTION_LENGTH} символов)."
        )
        return ADMIN_DIALOG

    try:
        await context.bot.send_message(
            chat_id=sender_id,
            text=f"Сообщение от администратора в анонимном диалоге:\n\n{text}",
        )
    except TelegramError:
        logger.exception("Could not send message to anonymous dialog %s", dialog_id)
        await message.reply_text("Не удалось доставить сообщение. Попробуй ещё раз.")
        return ADMIN_DIALOG

    add_dialog_message(dialog_id, "admin", text)
    mark_dialog_questions_answered(sender_id)
    return ADMIN_DIALOG


async def cancel_admin_dialog(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> int:
    await _delete_dialog_entry_notice(context)
    context.user_data.pop("active_dialog_id", None)
    await update.effective_message.reply_text(
        "Ты вышел из диалога. Чтобы открыть список, отправь /dialogs."
    )
    return ConversationHandler.END


# ответ на отдельный вопрос
async def reply_to_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    user = update.effective_user
    if BOT_ADMIN_ID is None or user.id != BOT_ADMIN_ID:
        await message.reply_text("Команда доступна только администратору бота.")
        return

    if len(context.args) < 2 or not context.args[0].isdigit():
        await message.reply_text("Формат: /reply <номер вопроса> <ответ>")
        return

    question_id = int(context.args[0])
    answer = message.text.split(maxsplit=2)[2].strip()
    if len(answer) > MAX_QUESTION_LENGTH:
        await message.reply_text(
            f"Ответ слишком длинный (максимум {MAX_QUESTION_LENGTH} символов)."
        )
        return

    question = get_question(question_id)
    if question is None:
        await message.reply_text("Вопрос с таким номером не найден.")
        return
    sender_id, status = question
    if sender_id == BOT_ADMIN_ID:
        await message.reply_text("Нельзя отвечать на собственные анонимные вопросы.")
        return
    if status != "pending":
        await message.reply_text(
            "На этот вопрос уже ответили или его не удалось доставить."
        )
        return

    try:
        await context.bot.send_message(
            chat_id=sender_id,
            text=f"Ответ на твой анонимный вопрос №{question_id}:\n\n{answer}",
        )
    except TelegramError:
        logger.exception("Could not send answer to anonymous question %s", question_id)
        await message.reply_text("Не удалось доставить ответ. Попробуй позже.")
        return

    dialog_id = get_or_create_dialog(sender_id)
    add_dialog_message(dialog_id, "admin", answer)
    set_question_status(question_id, "answered")
    await message.reply_text(f"Ответ на вопрос №{question_id} отправлен.")


async def cancel_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.effective_message.reply_text(
        "Отправка вопроса отменена.",
        reply_markup=QUESTION_BUTTON,
    )
    return ConversationHandler.END

from telegram import (
    CopyTextButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.ext import ContextTypes, ConversationHandler

from bot.config.states import OPISANIE
from bot.db.database import get_role_counts, save_user_role
from bot.handlers.question_handler import QUESTION_BUTTON


INFO_TITLE = "DROBOMAN INFO"
STANDOFF2_ID = "220703631"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    keyboard = [
        [InlineKeyboardButton("➡️ Друг", callback_data="role_friend")],
        [InlineKeyboardButton("📚 Прохожий", callback_data="role_stranger")],
        [InlineKeyboardButton("🤝 Знакомый", callback_data="role_acquaintance")],
    ]
    info_suffix = (
        ":\n"
        "\n"
        "username: @Droboman\n"
        "\n"
        "username(manager): @Drobomanager\n"
        "\n"        
        "country: Russia\n"
        "\n"
        "life direction: IT\n"
        "\n"
        "phone: Relme C75\n"
    )
    await update.effective_message.reply_text(
        f"{INFO_TITLE}{info_suffix}",
        reply_markup=InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        text=f"Standoff2 ID: {STANDOFF2_ID}",
                        copy_text=CopyTextButton(text=STANDOFF2_ID),
                    )
                ]
            ]
        ),
    )
    await update.effective_message.reply_text(
        "Привет! Ты кто ты?",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return OPISANIE


async def save_role(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    roles = {
        "role_friend": "Друг",
        "role_stranger": "Прохожий",
        "role_acquaintance": "Знакомый",
    }
    role = roles.get(query.data)
    if role is None:
        await query.edit_message_text("Неизвестный вариант.")
        return OPISANIE

    user = query.from_user
    save_user_role(
        telegram_id=user.id,
        role=role,
        username=user.username,
        first_name=user.first_name,
    )
    counts = get_role_counts()
    await query.edit_message_text(
        f"Сохранено: {role}\n\n"
        f"Друг — {counts['Друг']}\n"
        f"Прохожий — {counts['Прохожий']}\n"
        f"Знакомый — {counts['Знакомый']}",
        reply_markup=QUESTION_BUTTON,
    )
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.effective_message.reply_text("Диалог отменен.")
    return ConversationHandler.END

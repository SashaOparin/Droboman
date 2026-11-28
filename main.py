import logging
import warnings

from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    filters,
    ConversationHandler,
    PicklePersistence,
    CallbackQueryHandler,
)
from telegram.request import HTTPXRequest

# ===========================
from bot.config import BOT_ADMIN_ID, BOT_TOKEN

from bot.config.states import (
    OPISANIE,
    QUESTION,
    ADMIN_DIALOG_LIST,
    ADMIN_DIALOG,
)

from bot.db.database import create_tables

from bot.handlers import (
    begin_question,
    cancel,
    cancel_admin_dialog,
    cancel_question,
    exit_question,
    open_dialog,
    reply_to_question,
    save_role,
    send_dialog_message,
    show_dialogs,
    start,
    submit_question,
)
# =====================================================================

# логирование
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
warnings.filterwarnings(
    "ignore",
    message="If 'per_message=False'",
    category=Warning,
)
# ------------------------------------------------------------------------


if __name__ == "__main__":
    # Прямое соединение с Telegram без системных HTTP-прокси.
    http_request = HTTPXRequest(
        connect_timeout=10,
        read_timeout=10,
        write_timeout=10,
        pool_timeout=10,
        httpx_kwargs={"trust_env": False},
    )

    persistence = PicklePersistence("bot_cache")
    application = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .request(http_request)
        .get_updates_request(http_request)
        .persistence(persistence)
        .post_init(create_tables)
        .build()
    )

    # Handler - обработчик
    conversation = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            OPISANIE: [
                CallbackQueryHandler(
                    save_role,
                    pattern=r"^role_(friend|stranger|acquaintance)$",
                )
            ]
        },
        fallbacks=[CommandHandler("start", start)],
        persistent=True,
        name="conv_hand",
    )

    # анонимные вопросы
    question_message_filter = filters.TEXT & ~filters.COMMAND
    if BOT_ADMIN_ID is not None:
        question_message_filter &= ~filters.User(user_id=BOT_ADMIN_ID)
    question_conversation = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(
                begin_question,
                pattern=r"^ask_anonymous$",
            )
        ],
        states={
            QUESTION: [
                CallbackQueryHandler(
                    begin_question,
                    pattern=r"^ask_anonymous$",
                ),
                CallbackQueryHandler(
                    exit_question,
                    pattern=r"^exit_question$",
                ),
                MessageHandler(question_message_filter, submit_question)
            ]
        },
        fallbacks=[CommandHandler("cancel", cancel_question)],
        persistent=True,
        name="question_conv",
    )

    # ответы администратора в анонимных диалогах
    admin_dialog_conversation = ConversationHandler(
        entry_points=[
            CommandHandler("dialogs", show_dialogs),
            CallbackQueryHandler(
                open_dialog,
                pattern=r"^open_dialog_\d+(?:_page_\d+)?$",
            ),
        ],
        states={
            ADMIN_DIALOG_LIST: [
                CallbackQueryHandler(
                    open_dialog,
                    pattern = r"^open_dialog_\d+(?:_page_\d+)?$",
                ),
                CallbackQueryHandler(
                    show_dialogs,
                    pattern=r"^dialogs(?:_page_\d+)?$",
                ),
            ],
            ADMIN_DIALOG: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    send_dialog_message,
                ),
                CallbackQueryHandler(
                    open_dialog,
                    pattern=r"^open_dialog_\d+(?:_page_\d+)?$",
                ),
                CallbackQueryHandler(
                    show_dialogs,
                    pattern=r"^dialogs(?:_page_\d+)?$",
                ),
            ],
        },
        fallbacks=[
            CommandHandler("dialogs", show_dialogs),
            CommandHandler("cancel", cancel_admin_dialog),
        ],
        persistent=True,
        name="admin_dialog_conv",
    )

    # добавляем обработчики в приложение
    application.add_handler(conversation)
    application.add_handler(question_conversation)
    application.add_handler(admin_dialog_conversation)
    application.add_handler(CommandHandler("reply", reply_to_question))
    application.run_polling()

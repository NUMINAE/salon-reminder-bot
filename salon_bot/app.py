"""Builds the Application: every handler and the reminder job."""

import logging
import os

from telegram import BotCommand
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    filters,
)

from salon_bot import config
from salon_bot import database as db
from salon_bot import timeutil as tu
from salon_bot.handlers import appointments, booking, home, reminders, settings
from salon_bot.ui import (
    ADD_PATTERN,
    CONTACT,
    CONTACT_CHOICE,
    DATE_OTHER,
    DATE_STEP,
    NAME,
    NAV_PATTERN,
    SERVICE,
    SERVICE_OTHER,
    TEXT_INPUT_FILTER,
    TIME_OTHER,
    TIME_STEP,
    TZ_INPUT,
    TZ_SET_PATTERN,
)

logger = logging.getLogger(__name__)


# ---------- setup ----------


async def post_init(application: Application):
    await application.bot.set_my_commands(
        [
            BotCommand("start", "Open the main menu"),
            BotCommand("add", "Add an appointment"),
            BotCommand("today", "Today's schedule"),
            BotCommand("tomorrow", "Tomorrow's schedule"),
            BotCommand("list", "Upcoming appointments"),
            BotCommand("cancel", "Abort current action"),
        ]
    )


def build_application(token=None, builder=None):
    """Create the Application with every handler and the reminder job attached."""
    # A database from before UTC storage is converted inside init_db(), so the
    # zone from .env has to be known first.
    tu.set_zone(None)
    tu.set_zone((os.getenv("SALON_TIMEZONE") or "").strip() or None)
    db.init_db()
    settings.load_timezone()
    builder = builder or Application.builder()
    app = builder.token(token or config.BOT_TOKEN).post_init(post_init).build()

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("add", booking.add_start),
            CallbackQueryHandler(booking.add_start, pattern="^menu:add$"),
            CallbackQueryHandler(booking.add_start, pattern="^add:another$"),
            CallbackQueryHandler(booking.reschedule_start, pattern=r"^appt:reschedule:\d+$"),
            MessageHandler(filters.Regex(ADD_PATTERN), booking.add_start),
            CallbackQueryHandler(settings.cb_tz_other, pattern="^tz:other$"),
        ],
        states={
            NAME: [MessageHandler(TEXT_INPUT_FILTER, booking.add_name)],
            SERVICE: [CallbackQueryHandler(booking.service_chosen, pattern=r"^svc:")],
            SERVICE_OTHER: [MessageHandler(TEXT_INPUT_FILTER, booking.service_typed)],
            DATE_STEP: [CallbackQueryHandler(booking.date_chosen, pattern=r"^date:")],
            DATE_OTHER: [MessageHandler(TEXT_INPUT_FILTER, booking.date_typed)],
            TIME_STEP: [CallbackQueryHandler(booking.time_chosen, pattern=r"^time:")],
            TIME_OTHER: [MessageHandler(TEXT_INPUT_FILTER, booking.time_typed)],
            CONTACT_CHOICE: [
                CallbackQueryHandler(booking.contact_chosen, pattern=r"^contact:(link|id|none|reuse)$")
            ],
            CONTACT: [MessageHandler(TEXT_INPUT_FILTER, booking.add_contact)],
            TZ_INPUT: [
                MessageHandler(TEXT_INPUT_FILTER, settings.tz_typed),
                CallbackQueryHandler(settings.cb_settings_from_tz, pattern="^menu:settings$"),
                CallbackQueryHandler(settings.cb_tz_set, pattern=TZ_SET_PATTERN),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", booking.cancel),
            CallbackQueryHandler(home.show_home, pattern="^menu:home$"),
            MessageHandler(filters.Regex(ADD_PATTERN), booking.add_start),
            MessageHandler(filters.Regex(NAV_PATTERN), home.reply_keyboard_dispatch),
        ],
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("start", home.start))
    app.add_handler(CommandHandler("today", home.today))
    app.add_handler(CommandHandler("tomorrow", home.tomorrow))
    app.add_handler(CommandHandler("list", home.list_upcoming))
    app.add_handler(CommandHandler("delete", home.delete))
    app.add_handler(MessageHandler(filters.Regex(NAV_PATTERN), home.reply_keyboard_dispatch))

    app.add_handler(CallbackQueryHandler(home.show_home, pattern="^menu:home$"))
    app.add_handler(CallbackQueryHandler(home.cb_menu_today, pattern="^menu:today$"))
    app.add_handler(CallbackQueryHandler(home.cb_menu_tomorrow, pattern="^menu:tomorrow$"))
    app.add_handler(CallbackQueryHandler(home.cb_menu_upcoming, pattern="^menu:upcoming$"))
    app.add_handler(CallbackQueryHandler(home.cb_menu_manage, pattern="^menu:manage$"))
    app.add_handler(CallbackQueryHandler(home.cb_menu_settings, pattern="^menu:settings$"))
    app.add_handler(CallbackQueryHandler(booking.cb_add_done, pattern="^add:done$"))
    app.add_handler(CallbackQueryHandler(settings.cb_tz_menu, pattern="^tz:menu$"))
    app.add_handler(CallbackQueryHandler(settings.cb_tz_set, pattern=TZ_SET_PATTERN))

    app.add_handler(CallbackQueryHandler(appointments.cb_appt_view, pattern=r"^appt:view:\d+$"))
    app.add_handler(CallbackQueryHandler(appointments.cb_appt_edit, pattern=r"^appt:edit:\d+$"))
    app.add_handler(
        CallbackQueryHandler(appointments.cb_appt_status, pattern=r"^appt:status:\d+:(confirmed|cancelled)$")
    )
    app.add_handler(CallbackQueryHandler(appointments.cb_appt_delete, pattern=r"^appt:delete:\d+$"))
    app.add_handler(
        CallbackQueryHandler(appointments.cb_appt_delete_confirm, pattern=r"^appt:delete_confirm:\d+$")
    )
    app.add_handler(
        CallbackQueryHandler(appointments.cb_appt_delete_cancel, pattern=r"^appt:delete_cancel:\d+$")
    )
    app.add_handler(CallbackQueryHandler(appointments.cb_appt_invite, pattern=r"^appt:invite:\d+$"))
    app.add_handler(CallbackQueryHandler(appointments.cb_appt_relink, pattern=r"^appt:relink:\d+$"))

    app.add_handler(CallbackQueryHandler(reminders.rem_confirm, pattern=r"^rem:confirm:\d+$"))
    app.add_handler(CallbackQueryHandler(reminders.rem_cancel_ask, pattern=r"^rem:cancel_ask:\d+$"))
    app.add_handler(CallbackQueryHandler(reminders.rem_cancel_yes, pattern=r"^rem:cancel_yes:\d+$"))
    app.add_handler(CallbackQueryHandler(reminders.rem_cancel_no, pattern=r"^rem:cancel_no:\d+$"))
    app.add_handler(CallbackQueryHandler(reminders.rem_undo, pattern=r"^rem:undo:\d+$"))

    app.job_queue.run_repeating(reminders.check_reminders, interval=300, first=10)
    return app


def main():
    config.setup_logging()
    config.check()
    app = build_application()
    print("Bot is running. Press Ctrl+C to stop.")
    app.run_polling()

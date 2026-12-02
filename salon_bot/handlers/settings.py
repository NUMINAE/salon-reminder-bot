"""Settings: the salon time zone."""

import logging
import os

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ContextTypes,
    ConversationHandler,
)

from salon_bot import database as db
from salon_bot import timeutil as tu
from salon_bot.handlers.home import cb_menu_settings
from salon_bot.ui import (
    DIVIDER,
    TZ_INPUT,
    owner_only,
    salon_now_line,
    settings_markup,
    timezone_line,
    timezone_menu_markup,
)

logger = logging.getLogger(__name__)


def load_timezone():
    """Pick up the saved zone. SALON_TIMEZONE in .env is only the starting value."""
    saved = db.get_setting("timezone")
    if saved and tu.set_zone(saved):
        return
    env_zone = (os.getenv("SALON_TIMEZONE") or "").strip()
    if env_zone and tu.set_zone(env_zone):
        db.set_setting("timezone", env_zone)
    elif env_zone:
        logger.warning("SALON_TIMEZONE=%r is not a known time zone; using the server clock.", env_zone)


def apply_timezone(name):
    """Switch the salon zone. Upcoming appointments keep their clock times.

    Returns how many appointments were carried over, or None if the name is unknown.
    """
    upcoming = [(row[0], tu.to_local(row[4]).replace(tzinfo=None)) for row in db.get_upcoming(limit=100000)]
    if not tu.set_zone(name):
        return None
    db.set_setting("timezone", name)
    db.move_upcoming_to_current_zone(upcoming)
    return len(upcoming)


# ---------- settings: time zone ----------


async def cb_tz_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return ConversationHandler.END
    await query.edit_message_text(
        f"<b>Time zone</b>\n{DIVIDER}\n{timezone_line()}\n\n"
        "Pick the zone your salon is in. Appointment times are shown and "
        "typed in this zone, and reminders follow it.",
        parse_mode="HTML",
        reply_markup=timezone_menu_markup(),
    )
    return ConversationHandler.END


def timezone_saved_text(name, carried):
    text = f"✅ <b>Time zone saved</b>\n{DIVIDER}\n{timezone_line()}\n{salon_now_line()}"
    if carried:
        noun = "appointment keeps its" if carried == 1 else "appointments keep their"
        text += f"\n\nYour {carried} upcoming {noun} clock time."
    return text


async def cb_tz_set(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not owner_only(update):
        await query.answer()
        return ConversationHandler.END
    name = query.data.split(":", 2)[2]
    carried = apply_timezone(name)
    if carried is None:
        await query.answer("That time zone isn't available on this server.", show_alert=True)
        return ConversationHandler.END
    await query.answer()
    await query.edit_message_text(
        timezone_saved_text(name, carried), parse_mode="HTML", reply_markup=settings_markup()
    )
    return ConversationHandler.END


async def cb_tz_other(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return ConversationHandler.END
    await query.edit_message_text(
        "Type your city or zone name.\nExamples: Yerevan, Lisbon, Asia/Almaty",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("« Back to settings", callback_data="menu:settings")]]
        ),
    )
    return TZ_INPUT


async def tz_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    matches = tu.find_zones(update.message.text)
    back = [InlineKeyboardButton("« Back to settings", callback_data="menu:settings")]
    if not matches:
        await update.message.reply_text(
            "Couldn't find that one. Try the nearest big city, or a zone name like Europe/Lisbon.",
            reply_markup=InlineKeyboardMarkup([back]),
        )
        return TZ_INPUT
    if len(matches) > 1:
        rows = [[InlineKeyboardButton(z, callback_data=f"tz:set:{z}")] for z in matches]
        await update.message.reply_text("Which one?", reply_markup=InlineKeyboardMarkup(rows + [back]))
        return ConversationHandler.END
    carried = apply_timezone(matches[0])
    await update.message.reply_text(
        timezone_saved_text(matches[0], carried), parse_mode="HTML", reply_markup=settings_markup()
    )
    return ConversationHandler.END


async def cb_settings_from_tz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await cb_menu_settings(update, context)
    return ConversationHandler.END

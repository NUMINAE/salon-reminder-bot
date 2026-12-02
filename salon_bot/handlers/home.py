"""Home menu, day lists, /start (including invite links) and the pinned keyboard."""

import html
import logging
from datetime import timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import (
    ContextTypes,
    ConversationHandler,
)

from salon_bot import config
from salon_bot import database as db
from salon_bot import timeutil as tu
from salon_bot.invites import INVITE_PREFIX, has_client
from salon_bot.ui import (
    BTN_SETTINGS,
    BTN_TODAY,
    BTN_TOMORROW,
    BTN_UPCOMING,
    DIVIDER,
    back_to_menu_keyboard,
    format_upcoming_html,
    home_text,
    main_menu_markup,
    owner_only,
    owner_reply_keyboard,
    settings_markup,
    settings_text,
    today_text,
    tomorrow_text,
)

logger = logging.getLogger(__name__)


# ---------- home / navigation ----------


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payload = context.args[0] if context.args else ""
    if payload.startswith(INVITE_PREFIX):
        await redeem_invite(update, context, payload[len(INVITE_PREFIX) :])
        return
    if owner_only(update):
        await update.message.reply_text(home_text(update), parse_mode="HTML", reply_markup=main_menu_markup())
        await update.message.reply_text(
            "Quick actions are pinned below.", reply_markup=owner_reply_keyboard()
        )
    else:
        await update.message.reply_text(
            "This bot sends appointment reminders.\n\n"
            "To get yours, open the invite link the salon sent you and press Start.\n\n"
            "No link? Give the salon this ID instead: "
            f"<code>{update.effective_user.id}</code>",
            parse_mode="HTML",
        )


async def redeem_invite(update: Update, context: ContextTypes.DEFAULT_TYPE, token):
    """A client opened their invite link: attach their Telegram account to the appointment."""
    user_id = update.effective_user.id
    appt = db.get_appointment_by_token(token) if token else None
    if not appt:
        await update.message.reply_text("This invite link is no longer valid. Ask the salon for a new one.")
        return

    appt_id, name, contact, service, time_str, status = appt
    t = tu.to_local(time_str)
    when = t.strftime("%a %d %b, %H:%M")
    service_esc = html.escape(service or "Appointment")

    if status == "cancelled":
        await update.message.reply_text(
            "This appointment was cancelled. Contact the salon to book a new time."
        )
        return
    if t < tu.now_utc():
        await update.message.reply_text("This appointment has already passed.")
        return
    if has_client(contact) and contact != str(user_id):
        await update.message.reply_text(
            "This invite link has already been used from another Telegram account. "
            "Ask the salon for a new one."
        )
        return

    already = has_client(contact)
    if not already:
        db.link_client(appt_id, user_id)

    if t - tu.now_utc() <= timedelta(hours=24):
        next_step = "Your reminder with Confirm and Cancel buttons will arrive here in a few minutes."
    else:
        next_step = "I will message you here 24 hours before, with buttons to confirm or cancel."
    title = "You are already linked" if already else "You are linked"
    await update.message.reply_text(
        f"✅ <b>{title}</b>\n{DIVIDER}\n{service_esc}\n{when}\n\n{next_step}", parse_mode="HTML"
    )
    if not already and user_id != config.OWNER_ID:
        await context.bot.send_message(
            chat_id=config.OWNER_ID,
            text=(
                f"🔗 {html.escape(name)} opened the invite link for #{appt_id} — "
                f"{service_esc}, {t.strftime('%d.%m.%Y at %H:%M')}. Reminders are on."
            ),
            parse_mode="HTML",
        )


async def show_home(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data.clear()
    if not owner_only(update):
        return ConversationHandler.END
    try:
        await query.edit_message_text(home_text(update), parse_mode="HTML", reply_markup=main_menu_markup())
    except TelegramError:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=home_text(update),
            parse_mode="HTML",
            reply_markup=main_menu_markup(),
        )
    return ConversationHandler.END


async def cb_menu_today(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    await query.edit_message_text(today_text(), parse_mode="HTML", reply_markup=back_to_menu_keyboard())


async def cb_menu_tomorrow(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    await query.edit_message_text(tomorrow_text(), parse_mode="HTML", reply_markup=back_to_menu_keyboard())


async def cb_menu_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    await query.edit_message_text(settings_text(), parse_mode="HTML", reply_markup=settings_markup())


async def render_upcoming(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = db.get_upcoming()
    text = format_upcoming_html(rows)
    if rows:
        markup = InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("🔧 Manage appointments", callback_data="menu:manage")],
                [InlineKeyboardButton("« Back to menu", callback_data="menu:home")],
            ]
        )
    else:
        markup = back_to_menu_keyboard()

    query = update.callback_query
    if query:
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
    else:
        await update.message.reply_text(text, parse_mode="HTML", reply_markup=markup)


async def list_upcoming(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not owner_only(update):
        return
    await render_upcoming(update, context)


async def cb_menu_upcoming(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    await render_upcoming(update, context)


async def cb_menu_manage(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    rows = db.get_upcoming()
    if not rows:
        await query.edit_message_text("Nothing to manage.", reply_markup=back_to_menu_keyboard())
        return

    kb_rows, row = [], []
    for r in rows:
        appt_id = r[0]
        row.append(InlineKeyboardButton(f"#{appt_id}", callback_data=f"appt:view:{appt_id}"))
        if len(row) == 5:
            kb_rows.append(row)
            row = []
    if row:
        kb_rows.append(row)
    kb_rows.append([InlineKeyboardButton("« Back to upcoming", callback_data="menu:upcoming")])
    kb_rows.append([InlineKeyboardButton("« Back to menu", callback_data="menu:home")])

    await query.edit_message_text(
        f"<b>Manage appointments</b>\n{DIVIDER}\nPick one to edit or delete:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(kb_rows),
    )


async def today(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not owner_only(update):
        return
    await update.message.reply_text(today_text(), parse_mode="HTML", reply_markup=back_to_menu_keyboard())


async def tomorrow(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not owner_only(update):
        return
    await update.message.reply_text(tomorrow_text(), parse_mode="HTML", reply_markup=back_to_menu_keyboard())


async def delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not owner_only(update):
        return
    if not context.args:
        await update.message.reply_text("Usage: /delete 3")
        return
    try:
        appt_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("That's not a valid ID.")
        return
    db.delete_appointment(appt_id)
    await update.message.reply_text(f"Deleted #{appt_id}.")


async def reply_keyboard_dispatch(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Routes taps on the persistent reply keyboard to the same screens the inline menu uses."""
    if not owner_only(update):
        return ConversationHandler.END
    text = update.message.text.strip()
    context.user_data.clear()
    if text == BTN_TODAY:
        await update.message.reply_text(today_text(), parse_mode="HTML", reply_markup=back_to_menu_keyboard())
    elif text == BTN_TOMORROW:
        await update.message.reply_text(
            tomorrow_text(), parse_mode="HTML", reply_markup=back_to_menu_keyboard()
        )
    elif text == BTN_UPCOMING:
        await render_upcoming(update, context)
    elif text == BTN_SETTINGS:
        await update.message.reply_text(settings_text(), parse_mode="HTML", reply_markup=settings_markup())
    return ConversationHandler.END

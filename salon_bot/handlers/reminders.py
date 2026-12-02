"""The reminder job and the client's Confirm / Cancel / Undo buttons."""

import contextlib
import html
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import (
    ContextTypes,
)

from salon_bot import config
from salon_bot import database as db
from salon_bot import timeutil as tu
from salon_bot.ui import DIVIDER, UNDO_WINDOW_SECONDS

logger = logging.getLogger(__name__)


# ---------- reminders ----------


def is_appointment_client(update: Update, contact) -> bool:
    """Reminder buttons only work for the client the reminder was sent to.

    Button data can be sent by a modified Telegram client, so the appointment
    number alone is not proof of who is pressing.
    """
    return str(update.effective_user.id) == str(contact)


def reminder_keyboard(appointment_id):
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Confirm", callback_data=f"rem:confirm:{appointment_id}"),
                InlineKeyboardButton("❌ Cancel", callback_data=f"rem:cancel_ask:{appointment_id}"),
            ]
        ]
    )


async def check_reminders(context: ContextTypes.DEFAULT_TYPE):
    rows = db.get_appointments_needing_reminder()
    for appt_id, name, contact, service, time_str in rows:
        t = tu.to_local(time_str)
        when = t.strftime("%d.%m.%Y at %H:%M")
        try:
            await context.bot.send_message(
                chat_id=int(contact),
                text=(
                    f"<b>Reminder</b>\n{DIVIDER}\n"
                    f"{html.escape(service or '')} appointment\n{when}\n\n"
                    "Please confirm or cancel."
                ),
                parse_mode="HTML",
                reply_markup=reminder_keyboard(appt_id),
            )
        except TelegramError as e:
            logger.warning(f"Could not send reminder for #{appt_id} to {contact}: {e}")
            await context.bot.send_message(
                chat_id=config.OWNER_ID,
                text=(
                    f"⚠️ Couldn't reach {html.escape(name)} for #{appt_id} "
                    f"({html.escape(service or '')}, {when}).\n"
                    "They may not have started the bot yet."
                ),
                parse_mode="HTML",
            )
        db.mark_reminder_sent(appt_id)

    # Appointments inside the 24h window whose invite link was never opened:
    # tell the owner once. If the client links later, link_client() re-arms the reminder.
    for appt_id, name, service, time_str in db.get_unlinked_due():
        when = tu.to_local(time_str).strftime("%d.%m.%Y at %H:%M")
        await context.bot.send_message(
            chat_id=config.OWNER_ID,
            text=(
                f"⚠️ No reminder sent for #{appt_id}: {html.escape(name)} has not opened "
                f"the invite link yet ({html.escape(service or '')}, {when}).\n"
                "Send the link again or contact the client directly."
            ),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("🔗 Invite link", callback_data=f"appt:invite:{appt_id}")]]
            ),
        )
        db.mark_reminder_sent(appt_id)


def schedule_undo_expiry(context: ContextTypes.DEFAULT_TYPE, appt_id, chat_id, message_id):
    context.job_queue.run_once(_expire_undo, UNDO_WINDOW_SECONDS, data=(appt_id, chat_id, message_id))


async def _expire_undo(context: ContextTypes.DEFAULT_TYPE):
    appt_id, chat_id, message_id = context.job.data
    appt = db.get_appointment(appt_id)
    if not appt or appt[5] == "pending":
        return  # already undone, or changed since — leave the message alone
    with contextlib.suppress(TelegramError):
        await context.bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id, reply_markup=None)


async def rem_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.answer()
        await query.edit_message_text("This appointment no longer exists.")
        return

    _, name, contact, service, time_str, status = appt
    if not is_appointment_client(update, contact):
        await query.answer("This reminder is for someone else.", show_alert=True)
        return
    if status != "pending":
        await query.answer("Already updated.", show_alert=True)
        return
    await query.answer()

    db.update_status(appt_id, "confirmed")
    when = tu.to_local(time_str).strftime("%d.%m.%Y at %H:%M")
    service_esc, name_esc = html.escape(service or ""), html.escape(name)

    await query.edit_message_text(
        f"✅ <b>Confirmed</b>\n{DIVIDER}\n{service_esc} on {when}. See you then!",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("Undo", callback_data=f"rem:undo:{appt_id}")]]
        ),
    )
    await context.bot.send_message(
        chat_id=config.OWNER_ID,
        text=f"✅ {name_esc} confirmed #{appt_id} — {service_esc}, {when}.",
        parse_mode="HTML",
    )
    schedule_undo_expiry(context, appt_id, query.message.chat_id, query.message.message_id)


async def rem_cancel_ask(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.answer()
        await query.edit_message_text("This appointment no longer exists.")
        return

    _, name, contact, service, time_str, status = appt
    if not is_appointment_client(update, contact):
        await query.answer("This reminder is for someone else.", show_alert=True)
        return
    if status != "pending":
        await query.answer("Already updated.", show_alert=True)
        return
    await query.answer()

    when = tu.to_local(time_str).strftime("%d.%m.%Y at %H:%M")
    await query.edit_message_text(
        f"<b>Cancel this appointment?</b>\n{DIVIDER}\n{html.escape(service or '')} on {when}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("Yes, cancel", callback_data=f"rem:cancel_yes:{appt_id}"),
                    InlineKeyboardButton("No, go back", callback_data=f"rem:cancel_no:{appt_id}"),
                ]
            ]
        ),
    )


async def rem_cancel_no(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.answer()
        await query.edit_message_text("This appointment no longer exists.")
        return

    _, name, contact, service, time_str, status = appt
    if not is_appointment_client(update, contact):
        await query.answer("This reminder is for someone else.", show_alert=True)
        return
    await query.answer()
    when = tu.to_local(time_str).strftime("%d.%m.%Y at %H:%M")
    await query.edit_message_text(
        f"<b>Reminder</b>\n{DIVIDER}\n{html.escape(service or '')} appointment\n{when}\n\n"
        "Please confirm or cancel.",
        parse_mode="HTML",
        reply_markup=reminder_keyboard(appt_id),
    )


async def rem_cancel_yes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.answer()
        await query.edit_message_text("This appointment no longer exists.")
        return

    _, name, contact, service, time_str, status = appt
    if not is_appointment_client(update, contact):
        await query.answer("This reminder is for someone else.", show_alert=True)
        return
    if status != "pending":
        await query.answer("Already updated.", show_alert=True)
        return
    await query.answer()

    db.update_status(appt_id, "cancelled")
    when = tu.to_local(time_str).strftime("%d.%m.%Y at %H:%M")
    service_esc, name_esc = html.escape(service or ""), html.escape(name)

    await query.edit_message_text(
        f"❌ <b>Cancelled</b>\n{DIVIDER}\n{service_esc} on {when}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton("Undo", callback_data=f"rem:undo:{appt_id}")]]
        ),
    )
    await context.bot.send_message(
        chat_id=config.OWNER_ID,
        text=f"❌ CANCELLED: {name_esc} cancelled #{appt_id} — {service_esc}, {when}.",
        parse_mode="HTML",
    )
    schedule_undo_expiry(context, appt_id, query.message.chat_id, query.message.message_id)


async def rem_undo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.answer()
        await query.edit_message_text("This appointment no longer exists.")
        return

    _, name, contact, service, time_str, status = appt
    if not is_appointment_client(update, contact):
        await query.answer("This reminder is for someone else.", show_alert=True)
        return
    if status not in ("confirmed", "cancelled"):
        await query.answer("Nothing to undo.", show_alert=True)
        return
    await query.answer()

    was = status
    db.update_status(appt_id, "pending")
    when = tu.to_local(time_str).strftime("%d.%m.%Y at %H:%M")
    service_esc, name_esc = html.escape(service or ""), html.escape(name)

    await query.edit_message_text(
        f"<b>Reminder</b>\n{DIVIDER}\n{service_esc} appointment\n{when}\n\nPlease confirm or cancel.",
        parse_mode="HTML",
        reply_markup=reminder_keyboard(appt_id),
    )
    verb = "confirmation" if was == "confirmed" else "cancellation"
    await context.bot.send_message(
        chat_id=config.OWNER_ID,
        text=f"↩️ {name_esc} undid their {verb} for #{appt_id} — {service_esc}, {when}. Back to pending.",
        parse_mode="HTML",
    )

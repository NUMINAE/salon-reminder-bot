"""Actions on one appointment card: view, edit, status, delete, invite link."""

import html
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ContextTypes,
)

from salon_bot import database as db
from salon_bot import timeutil as tu
from salon_bot.invites import (
    has_client,
    invite_link,
    invite_message_for_client,
    invite_qr_png,
    new_invite_token,
    share_url,
)
from salon_bot.ui import DIVIDER, back_to_menu_keyboard, owner_only, render_appointment_card

logger = logging.getLogger(__name__)


# ---------- appointment card actions ----------


async def cb_appt_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.edit_message_text("This appointment no longer exists.")
        return
    text, markup = render_appointment_card(appt)
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=markup)


async def cb_appt_edit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.edit_message_text("This appointment no longer exists.")
        return

    _, name, contact, service, time_str, status = appt
    t = tu.to_local(time_str)
    text = (
        f"<b>Edit — {html.escape(name)}</b>\n{DIVIDER}\n"
        f"{html.escape(service or '')}\n{t.strftime('%a %d %b, %H:%M')}\n"
        f"Status: {status.capitalize()}"
    )
    buttons = [[InlineKeyboardButton("📅 Reschedule", callback_data=f"appt:reschedule:{appt_id}")]]
    if status != "confirmed":
        buttons.append(
            [InlineKeyboardButton("Mark confirmed", callback_data=f"appt:status:{appt_id}:confirmed")]
        )
    if status != "cancelled":
        buttons.append(
            [InlineKeyboardButton("Mark cancelled", callback_data=f"appt:status:{appt_id}:cancelled")]
        )
    buttons.append([InlineKeyboardButton("« Back", callback_data=f"appt:view:{appt_id}")])
    buttons.append([InlineKeyboardButton("« Back to menu", callback_data="menu:home")])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(buttons))


async def cb_appt_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    _, _, appt_id_str, status = query.data.split(":")
    appt_id = int(appt_id_str)
    db.update_status(appt_id, status)
    appt = db.get_appointment(appt_id)
    text, markup = render_appointment_card(appt)
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=markup)


async def cb_appt_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.edit_message_text("This appointment no longer exists.")
        return

    _, name, contact, service, time_str, status = appt
    await query.edit_message_text(
        f"Delete the appointment for <b>{html.escape(name)}</b> "
        f"({html.escape(service or '')})?\nThis can't be undone.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("🗑 Yes, delete", callback_data=f"appt:delete_confirm:{appt_id}"),
                    InlineKeyboardButton("Keep it", callback_data=f"appt:delete_cancel:{appt_id}"),
                ]
            ]
        ),
    )


async def cb_appt_delete_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    appt_id = int(query.data.split(":")[2])
    db.delete_appointment(appt_id)
    await query.edit_message_text(f"Deleted #{appt_id}.", reply_markup=back_to_menu_keyboard())


async def cb_appt_delete_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.edit_message_text("This appointment no longer exists.")
        return
    text, markup = render_appointment_card(appt)
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=markup)


async def cb_appt_invite(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show the invite link and QR code for an existing appointment."""
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.edit_message_text("This appointment no longer exists.")
        return

    _, name, contact, service, time_str, status = appt
    token = db.get_invite_token(appt_id)
    if not token:  # saved before invite links existed, or saved without reminders
        token = new_invite_token()
        db.set_invite_token(appt_id, token)

    link = invite_link(context.bot.username, token)
    client_text = invite_message_for_client(name, service, tu.to_local(time_str), link)
    linked = has_client(contact)
    state = "A client is linked and will get the reminder." if linked else "Nobody has opened this link yet."
    buttons = [[InlineKeyboardButton("📤 Send to client", url=share_url(link, client_text))]]
    if linked:
        buttons.append(
            [InlineKeyboardButton("♻️ Unlink and make a new link", callback_data=f"appt:relink:{appt_id}")]
        )
    buttons.append([InlineKeyboardButton("« Back", callback_data=f"appt:view:{appt_id}")])
    buttons.append([InlineKeyboardButton("« Back to menu", callback_data="menu:home")])

    await query.edit_message_text(
        f"<b>Invite link — {html.escape(name)}</b>\n{DIVIDER}\n"
        f"{state}\n\n<code>{html.escape(link)}</code>\n\n"
        "Tap Send to client, or forward the QR message below.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(buttons),
    )
    await context.bot.send_photo(
        chat_id=update.effective_chat.id, photo=invite_qr_png(link), caption=client_text
    )


async def cb_appt_relink(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Detach the linked client and issue a fresh link; the old link stops working."""
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.edit_message_text("This appointment no longer exists.")
        return
    db.unlink_client(appt_id, new_invite_token())
    text, markup = render_appointment_card(db.get_appointment(appt_id))
    await query.edit_message_text(
        f"<b>Client unlinked</b>\n{DIVIDER}\n{text}\n\n"
        "The old link no longer works. Open Invite link to get the new one.",
        parse_mode="HTML",
        reply_markup=markup,
    )

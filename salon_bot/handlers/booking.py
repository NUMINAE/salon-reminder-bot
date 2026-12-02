"""The /add conversation, also used to reschedule an appointment."""

import logging
from datetime import datetime, time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ContextTypes,
    ConversationHandler,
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
from salon_bot.ui import (
    CONTACT,
    CONTACT_CHOICE,
    DATE_OTHER,
    DATE_STEP,
    DIVIDER,
    NAME,
    SERVICE,
    SERVICE_OTHER,
    TIME_OTHER,
    TIME_STEP,
    back_to_menu_keyboard,
    contact_choice_keyboard,
    date_picker_keyboard,
    home_text,
    main_menu_markup,
    owner_only,
    render_appointment_card,
    service_picker_keyboard,
    time_picker_keyboard,
)

logger = logging.getLogger(__name__)


# ---------- /add + reschedule conversation ----------


async def add_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not owner_only(update):
        if update.callback_query:
            await update.callback_query.answer()
        return ConversationHandler.END

    context.user_data.clear()
    context.user_data["mode"] = "add"
    text = f"<b>New appointment</b>\n{DIVIDER}\nClient name?"

    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(
            text, parse_mode="HTML", reply_markup=back_to_menu_keyboard()
        )
    else:
        await update.message.reply_text(text, parse_mode="HTML", reply_markup=back_to_menu_keyboard())
    return NAME


async def reschedule_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return ConversationHandler.END

    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.edit_message_text("This appointment no longer exists.")
        return ConversationHandler.END

    context.user_data.clear()
    context.user_data["mode"] = "reschedule"
    context.user_data["appt_id"] = appt_id
    await query.edit_message_text(
        f"<b>Reschedule</b>\n{DIVIDER}\nPick a new date:",
        parse_mode="HTML",
        reply_markup=date_picker_keyboard(),
    )
    return DATE_STEP


async def add_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["client_name"] = update.message.text.strip()
    await update.message.reply_text(
        f"<b>Service</b>\n{DIVIDER}", parse_mode="HTML", reply_markup=service_picker_keyboard()
    )
    return SERVICE


async def service_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    _, value = query.data.split(":", 1)
    if value == "other":
        await query.edit_message_text("Type the service name:", reply_markup=back_to_menu_keyboard())
        return SERVICE_OTHER

    context.user_data["service"] = value
    await query.edit_message_text(
        f"<b>Date</b>\n{DIVIDER}", parse_mode="HTML", reply_markup=date_picker_keyboard()
    )
    return DATE_STEP


async def service_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["service"] = update.message.text.strip()
    await update.message.reply_text(
        f"<b>Date</b>\n{DIVIDER}", parse_mode="HTML", reply_markup=date_picker_keyboard()
    )
    return DATE_STEP


async def date_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    _, value = query.data.split(":", 1)
    if value == "other":
        await query.edit_message_text(
            "Type the date as DD.MM.YYYY\nExample: 25.12.2026", reply_markup=back_to_menu_keyboard()
        )
        return DATE_OTHER

    context.user_data["date"] = datetime.strptime(value, "%Y-%m-%d").date()
    await query.edit_message_text(
        f"<b>Time</b>\n{DIVIDER}", parse_mode="HTML", reply_markup=time_picker_keyboard()
    )
    return TIME_STEP


async def date_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    try:
        d = datetime.strptime(text, "%d.%m.%Y").date()
    except ValueError:
        await update.message.reply_text(
            "Couldn't read that. Use DD.MM.YYYY\nExample: 25.12.2026", reply_markup=back_to_menu_keyboard()
        )
        return DATE_OTHER

    if d < tu.today():
        await update.message.reply_text(
            "That's in the past. Try again.", reply_markup=back_to_menu_keyboard()
        )
        return DATE_OTHER

    context.user_data["date"] = d
    await update.message.reply_text(
        f"<b>Time</b>\n{DIVIDER}", parse_mode="HTML", reply_markup=time_picker_keyboard()
    )
    return TIME_STEP


async def finish_time_selection(update: Update, context: ContextTypes.DEFAULT_TYPE, appointment_time):
    context.user_data["appointment_time"] = appointment_time
    query = update.callback_query

    if context.user_data.get("mode") == "reschedule":
        appt_id = context.user_data["appt_id"]
        db.update_appointment_time(appt_id, appointment_time)
        appt = db.get_appointment(appt_id)
        card_text, markup = render_appointment_card(appt)
        text = f"<b>Rescheduled</b>\n{DIVIDER}\n{card_text}"
        if query:
            await query.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
        else:
            await update.message.reply_text(text, parse_mode="HTML", reply_markup=markup)
        context.user_data.clear()
        return ConversationHandler.END

    name = context.user_data["client_name"]
    known_contact = db.find_linked_contact(name)
    context.user_data["known_contact"] = known_contact
    text = (
        f"<b>Reminders</b>\n{DIVIDER}\n"
        "How should the client get the reminder?\n\n"
        "An invite link is the easy way: you send it, the client presses Start once."
    )
    markup = contact_choice_keyboard(reuse_name=name if known_contact else None)
    if query:
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
    else:
        await update.message.reply_text(text, parse_mode="HTML", reply_markup=markup)
    return CONTACT_CHOICE


async def time_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    _, value = query.data.split(":", 1)

    if value == "other":
        await query.answer()
        await query.edit_message_text(
            "Type the time as HH:MM (24h)\nExample: 14:30", reply_markup=back_to_menu_keyboard()
        )
        return TIME_OTHER

    h, m = map(int, value.split(":"))
    d = context.user_data.get("date")
    if d is None:
        await query.answer("Session expired, please start again.", show_alert=True)
        context.user_data.clear()
        return ConversationHandler.END

    appointment_time = tu.to_utc(datetime.combine(d, time(h, m)))  # typed as salon time
    if appointment_time < tu.now_utc():
        await query.answer("That time has already passed.", show_alert=True)
        return TIME_STEP

    await query.answer()
    return await finish_time_selection(update, context, appointment_time)


async def time_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    try:
        parsed = datetime.strptime(text, "%H:%M").time()
    except ValueError:
        await update.message.reply_text(
            "Couldn't read that. Use HH:MM (24h)\nExample: 14:30", reply_markup=back_to_menu_keyboard()
        )
        return TIME_OTHER

    d = context.user_data.get("date")
    if d is None:
        await update.message.reply_text(
            "Session expired, please start again.", reply_markup=back_to_menu_keyboard()
        )
        context.user_data.clear()
        return ConversationHandler.END

    appointment_time = tu.to_utc(datetime.combine(d, parsed))  # typed as salon time
    if appointment_time < tu.now_utc():
        await update.message.reply_text(
            "That's in the past. Try again.", reply_markup=back_to_menu_keyboard()
        )
        return TIME_OTHER

    return await finish_time_selection(update, context, appointment_time)


async def add_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contact = update.message.text.strip()

    if not contact.lstrip("-").isdigit():
        await update.message.reply_text(
            "That needs to be a numeric Telegram ID, not a username.\n\n"
            "The client gets theirs by sending /start to this bot.\n"
            "Send 0 to save without reminders.",
            reply_markup=back_to_menu_keyboard(),
        )
        return CONTACT

    return await save_new_appointment(update, context, contact)


async def contact_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    _, value = query.data.split(":", 1)
    if "appointment_time" not in context.user_data:
        await query.answer("Session expired, please start again.", show_alert=True)
        context.user_data.clear()
        return ConversationHandler.END
    await query.answer()

    if value == "id":
        await query.edit_message_text(
            "Client's Telegram user ID? (numbers only)\n\n"
            "The client can see theirs by sending /start to this bot.",
            reply_markup=back_to_menu_keyboard(),
        )
        return CONTACT
    if value == "reuse" and context.user_data.get("known_contact"):
        return await save_new_appointment(update, context, context.user_data["known_contact"])
    if value == "none":
        return await save_new_appointment(update, context, "0", with_invite=False)
    return await save_new_appointment(update, context, None)


async def save_new_appointment(update: Update, context: ContextTypes.DEFAULT_TYPE, contact, with_invite=True):
    """Store the appointment from the /add flow and show the summary.

    contact is a Telegram ID string, "0" for no reminders, or None when the
    client will link themselves through the invite link.
    """
    token = new_invite_token() if with_invite else None
    appointment_id = db.add_appointment(
        context.user_data["client_name"],
        contact,
        context.user_data["service"],
        context.user_data["appointment_time"],
        invite_token=token,
    )
    appt = db.get_appointment(appointment_id)
    card_text, _ = render_appointment_card(appt)
    context.user_data.clear()

    buttons = [
        [InlineKeyboardButton("➕ Add another", callback_data="add:another")],
        [InlineKeyboardButton("✅ Done", callback_data="add:done")],
    ]
    text = f"<b>Appointment saved</b>\n{DIVIDER}\n{card_text}"
    waiting_for_link = contact is None

    if waiting_for_link:
        link = invite_link(context.bot.username, token)
        client_text = invite_message_for_client(appt[1], appt[3], tu.to_local(appt[4]), link)
        text += (
            "\n\n<b>Next: send the client their link</b>\n"
            "Tap Send to client, or forward the QR message below."
        )
        buttons.insert(0, [InlineKeyboardButton("📤 Send to client", url=share_url(link, client_text))])
    elif has_client(contact):
        text += "\n<i>Reminder will be sent 24h before.</i>"

    markup = InlineKeyboardMarkup(buttons)
    query = update.callback_query
    if query:
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
    else:
        await update.message.reply_text(text, parse_mode="HTML", reply_markup=markup)

    if waiting_for_link:
        await context.bot.send_photo(
            chat_id=update.effective_chat.id,
            photo=invite_qr_png(link),
            caption=client_text,
        )
    return ConversationHandler.END


async def cb_add_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not owner_only(update):
        return
    await query.edit_message_text(home_text(update), parse_mode="HTML", reply_markup=main_menu_markup())


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Cancelled.", reply_markup=back_to_menu_keyboard())
    return ConversationHandler.END

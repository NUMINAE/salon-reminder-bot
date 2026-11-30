import os
import re
import html
import logging
import secrets
from io import BytesIO
from urllib.parse import quote
from datetime import datetime, date, time, timedelta

import segno
from dotenv import load_dotenv
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, BotCommand
)
from telegram.error import TelegramError
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ConversationHandler, ContextTypes, filters, CallbackQueryHandler
)
import database as db
import timeutil as tu

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID"))

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

# Conversation steps
(NAME, SERVICE, SERVICE_OTHER, DATE_STEP, DATE_OTHER, TIME_STEP, TIME_OTHER,
 CONTACT_CHOICE, CONTACT) = range(9)
TZ_INPUT = 20  # Settings: typing a time zone name
TZ_SET_PATTERN = r"^tz:set:[A-Za-z0-9_+\-/]+$"

SERVICES = ["Haircut", "Colouring", "Manicure", "Pedicure", "Styling", "Treatment"]
DIVIDER = "──────────────────"
UNDO_WINDOW_SECONDS = 300  # how long the Undo button stays on a reminder response
INVITE_PREFIX = "inv-"  # /start payload prefix for client invite links

# Persistent reply-keyboard labels (owner only)
BTN_ADD = "➕ Add"
BTN_TODAY = "📅 Today"
BTN_TOMORROW = "📆 Tomorrow"
BTN_UPCOMING = "📋 Upcoming"
BTN_SETTINGS = "⚙️ Settings"
NAV_LABELS = [BTN_TODAY, BTN_TOMORROW, BTN_UPCOMING, BTN_SETTINGS]
NAV_PATTERN = "^(" + "|".join(re.escape(l) for l in NAV_LABELS) + ")$"
ADD_PATTERN = f"^{re.escape(BTN_ADD)}$"
ALL_NAV_PATTERN = "^(" + "|".join(re.escape(l) for l in [BTN_ADD] + NAV_LABELS) + ")$"

# Text-input states must not swallow taps on the persistent reply keyboard.
TEXT_INPUT_FILTER = filters.TEXT & ~filters.COMMAND & ~filters.Regex(ALL_NAV_PATTERN)


def owner_only(update: Update) -> bool:
    return update.effective_user.id == OWNER_ID


def status_mark(status):
    return "✅" if status == "confirmed" else "❌" if status == "cancelled" else "•"


def pad_esc(text, width):
    text = (text or "")[:width].ljust(width)
    return html.escape(text)


# ---------- keyboards ----------

def main_menu_markup():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Add appointment", callback_data="menu:add")],
        [InlineKeyboardButton("Today", callback_data="menu:today"),
         InlineKeyboardButton("Tomorrow", callback_data="menu:tomorrow")],
        [InlineKeyboardButton("📋 Upcoming", callback_data="menu:upcoming")],
        [InlineKeyboardButton("⚙️ Settings", callback_data="menu:settings")],
    ])


def owner_reply_keyboard():
    return ReplyKeyboardMarkup(
        [[BTN_ADD, BTN_TODAY, BTN_TOMORROW], [BTN_UPCOMING, BTN_SETTINGS]],
        resize_keyboard=True,
        is_persistent=True,
    )


def back_to_menu_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("« Back to menu", callback_data="menu:home")]])


def service_picker_keyboard():
    rows, row = [], []
    for s in SERVICES:
        row.append(InlineKeyboardButton(s, callback_data=f"svc:{s}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("Other…", callback_data="svc:other")])
    rows.append([InlineKeyboardButton("« Back to menu", callback_data="menu:home")])
    return InlineKeyboardMarkup(rows)


def date_picker_keyboard():
    today_d = tu.today()
    rows, row = [], []
    for i in range(7):
        d = today_d + timedelta(days=i)
        if i == 0:
            label = "Today"
        elif i == 1:
            label = "Tomorrow"
        else:
            label = d.strftime("%a %d")
        row.append(InlineKeyboardButton(label, callback_data=f"date:{d.isoformat()}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("Type a date instead", callback_data="date:other")])
    rows.append([InlineKeyboardButton("« Back to menu", callback_data="menu:home")])
    return InlineKeyboardMarkup(rows)


def time_picker_keyboard():
    slots = []
    cur = datetime.combine(date.today(), time(9, 0))
    end = datetime.combine(date.today(), time(20, 0))
    while cur <= end:
        slots.append(cur.strftime("%H:%M"))
        cur += timedelta(minutes=30)
    rows, row = [], []
    for s in slots:
        row.append(InlineKeyboardButton(s, callback_data=f"time:{s}"))
        if len(row) == 4:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("Type a time instead", callback_data="time:other")])
    rows.append([InlineKeyboardButton("« Back to menu", callback_data="menu:home")])
    return InlineKeyboardMarkup(rows)


def contact_choice_keyboard(reuse_name=None):
    rows = []
    if reuse_name:
        rows.append([InlineKeyboardButton(
            f"✅ Use {reuse_name[:20]}'s Telegram", callback_data="contact:reuse")])
    rows.append([InlineKeyboardButton("🔗 Invite link (recommended)", callback_data="contact:link")])
    rows.append([InlineKeyboardButton("🔢 Enter Telegram ID", callback_data="contact:id")])
    rows.append([InlineKeyboardButton("Save without reminders", callback_data="contact:none")])
    rows.append([InlineKeyboardButton("« Back to menu", callback_data="menu:home")])
    return InlineKeyboardMarkup(rows)


# ---------- invite links ----------

def new_invite_token():
    return secrets.token_urlsafe(9)  # 12 URL-safe characters


def has_client(contact):
    return contact not in (None, "", "0")


def invite_link(bot_username, token):
    return f"https://t.me/{bot_username}?start={INVITE_PREFIX}{token}"


def invite_message_for_client(name, service, appointment_dt, link):
    """Plain text the owner can send to the client as it is."""
    what = f"{service} appointment" if service else "appointment"
    return (
        f"Hi {name}, your {what} is on "
        f"{appointment_dt.strftime('%a %d %b')} at {appointment_dt.strftime('%H:%M')}.\n"
        "Open this link and press Start to get a reminder the day before, "
        "with buttons to confirm or cancel:\n"
        f"{link}"
    )


def share_url(link, text):
    return f"https://t.me/share/url?url={quote(link, safe='')}&text={quote(text, safe='')}"


def invite_qr_png(link):
    buf = BytesIO()
    segno.make(link, error="m").save(buf, kind="png", scale=12, border=3, dark="#111111", light="#ffffff")
    buf.seek(0)
    buf.name = "invite-qr.png"
    return buf


def reminder_status_line(contact, token):
    if has_client(contact):
        return "🔔 Reminders on: client linked"
    if token:
        return "🔗 Waiting for the client to open the invite link"
    return "🔕 No reminders: no client linked"


# ---------- rendering ----------

def render_appointment_card(appt):
    appt_id, name, contact, service, time_str, status = appt
    t = tu.to_local(time_str)
    token = db.get_invite_token(appt_id)
    text = (
        f"{status_mark(status)} <b>{html.escape(name)}</b> — {html.escape(service or '')}\n"
        f"{t.strftime('%a %d %b, %H:%M')}\n"
        f"<i>#{appt_id} · {status.capitalize()}</i>\n"
        f"{reminder_status_line(contact, token)}"
    )
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("✏️ Edit", callback_data=f"appt:edit:{appt_id}"),
         InlineKeyboardButton("🗑 Delete", callback_data=f"appt:delete:{appt_id}")],
        [InlineKeyboardButton("🔗 Invite link", callback_data=f"appt:invite:{appt_id}")],
        [InlineKeyboardButton("« Back to menu", callback_data="menu:home")],
    ])
    return text, markup


def format_day_html(rows, title):
    header = f"<b>{title}</b>\n{DIVIDER}"
    if not rows:
        return f"{header}\nNothing scheduled."
    lines = []
    for row in rows:
        appt_id, name, contact, service, time_str, status = row
        t = tu.to_local(time_str)
        lines.append(
            f"{status_mark(status)} {t.strftime('%H:%M')}  "
            f"{pad_esc(name, 12)} {pad_esc(service, 10)} #{appt_id}"
        )
    return f"{header}\n<pre>" + "\n".join(lines) + "</pre>"


def format_upcoming_html(rows):
    header = f"<b>Upcoming</b>\n{DIVIDER}"
    if not rows:
        return f"{header}\nNothing scheduled."
    lines = []
    for row in rows:
        appt_id, name, contact, service, time_str, status = row
        t = tu.to_local(time_str)
        lines.append(
            f"{status_mark(status)} {t.strftime('%d.%m %H:%M')}  "
            f"{pad_esc(name, 12)} {pad_esc(service, 10)} #{appt_id}"
        )
    return f"{header}\n<pre>" + "\n".join(lines) + "</pre>"


def today_text():
    return format_day_html(db.get_appointments_for_day(tu.today()), "Today")


def tomorrow_text():
    return format_day_html(db.get_appointments_for_day(tu.today() + timedelta(days=1)), "Tomorrow")


def timezone_line():
    name = tu.zone_name()
    if name:
        return f"🌍 Time zone: <b>{html.escape(name)}</b> ({tu.offset_label()})"
    return f"⚠️ Time zone: not set, using the server clock ({tu.offset_label()})"


def salon_now_line():
    return f"🕒 Salon time now: {tu.now_local().strftime('%a %d %b, %H:%M')}"


def settings_text():
    return (
        f"<b>Settings</b>\n{DIVIDER}\n"
        f"{timezone_line()}\n{salon_now_line()}\n\n"
        f"Owner ID: <code>{OWNER_ID}</code>\n"
        "Reminders: checked every 5 minutes, sent 24h before each appointment."
    )


def settings_markup():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🌍 Change time zone", callback_data="tz:menu")],
        [InlineKeyboardButton("« Back to menu", callback_data="menu:home")],
    ])


def timezone_menu_markup():
    rows, row = [], []
    for zone in tu.COMMON_ZONES:
        mark = "✓ " if zone == tu.zone_name() else ""
        row.append(InlineKeyboardButton(mark + zone.split("/")[-1].replace("_", " "),
                                        callback_data=f"tz:set:{zone}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("Type another…", callback_data="tz:other")])
    rows.append([InlineKeyboardButton("« Back to settings", callback_data="menu:settings")])
    return InlineKeyboardMarkup(rows)


def home_text(update: Update):
    text = (
        f"<b>Salon Reminder Bot</b>\n{DIVIDER}\n"
        f"{salon_now_line()}\n"
        f"Your Telegram ID: <code>{update.effective_user.id}</code>"
    )
    if not tu.zone_name():
        text += "\n\n⚠️ Set your salon's time zone in Settings so reminders use the right clock."
    return text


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


# ---------- home / navigation ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payload = context.args[0] if context.args else ""
    if payload.startswith(INVITE_PREFIX):
        await redeem_invite(update, context, payload[len(INVITE_PREFIX):])
        return
    if owner_only(update):
        await update.message.reply_text(
            home_text(update), parse_mode="HTML", reply_markup=main_menu_markup()
        )
        await update.message.reply_text(
            "Quick actions are pinned below.", reply_markup=owner_reply_keyboard()
        )
    else:
        await update.message.reply_text(
            "This bot sends appointment reminders.\n\n"
            "To get yours, open the invite link the salon sent you and press Start.\n\n"
            "No link? Give the salon this ID instead: "
            f"<code>{update.effective_user.id}</code>",
            parse_mode="HTML"
        )


async def redeem_invite(update: Update, context: ContextTypes.DEFAULT_TYPE, token):
    """A client opened their invite link: attach their Telegram account to the appointment."""
    user_id = update.effective_user.id
    appt = db.get_appointment_by_token(token) if token else None
    if not appt:
        await update.message.reply_text(
            "This invite link is no longer valid. Ask the salon for a new one."
        )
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
        f"✅ <b>{title}</b>\n{DIVIDER}\n{service_esc}\n{when}\n\n{next_step}",
        parse_mode="HTML"
    )
    if not already and user_id != OWNER_ID:
        await context.bot.send_message(
            chat_id=OWNER_ID,
            text=(
                f"🔗 {html.escape(name)} opened the invite link for #{appt_id} — "
                f"{service_esc}, {t.strftime('%d.%m.%Y at %H:%M')}. Reminders are on."
            ),
            parse_mode="HTML"
        )


async def show_home(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data.clear()
    if not owner_only(update):
        return ConversationHandler.END
    try:
        await query.edit_message_text(
            home_text(update), parse_mode="HTML", reply_markup=main_menu_markup()
        )
    except TelegramError:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=home_text(update), parse_mode="HTML", reply_markup=main_menu_markup()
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
        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔧 Manage appointments", callback_data="menu:manage")],
            [InlineKeyboardButton("« Back to menu", callback_data="menu:home")],
        ])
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
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb_rows)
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
        await update.message.reply_text(tomorrow_text(), parse_mode="HTML", reply_markup=back_to_menu_keyboard())
    elif text == BTN_UPCOMING:
        await render_upcoming(update, context)
    elif text == BTN_SETTINGS:
        await update.message.reply_text(settings_text(), parse_mode="HTML", reply_markup=settings_markup())
    return ConversationHandler.END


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
        parse_mode="HTML", reply_markup=timezone_menu_markup()
    )
    return ConversationHandler.END


def timezone_saved_text(name, carried):
    text = (
        f"✅ <b>Time zone saved</b>\n{DIVIDER}\n"
        f"{timezone_line()}\n{salon_now_line()}"
    )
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
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("« Back to settings", callback_data="menu:settings")]
        ])
    )
    return TZ_INPUT


async def tz_typed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    matches = tu.find_zones(update.message.text)
    back = [InlineKeyboardButton("« Back to settings", callback_data="menu:settings")]
    if not matches:
        await update.message.reply_text(
            "Couldn't find that one. Try the nearest big city, or a zone name "
            "like Europe/Lisbon.",
            reply_markup=InlineKeyboardMarkup([back])
        )
        return TZ_INPUT
    if len(matches) > 1:
        rows = [[InlineKeyboardButton(z, callback_data=f"tz:set:{z}")] for z in matches]
        await update.message.reply_text(
            "Which one?", reply_markup=InlineKeyboardMarkup(rows + [back])
        )
        return ConversationHandler.END
    carried = apply_timezone(matches[0])
    await update.message.reply_text(
        timezone_saved_text(matches[0], carried), parse_mode="HTML", reply_markup=settings_markup()
    )
    return ConversationHandler.END


async def cb_settings_from_tz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await cb_menu_settings(update, context)
    return ConversationHandler.END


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
        parse_mode="HTML", reply_markup=date_picker_keyboard()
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
            "Type the date as DD.MM.YYYY\nExample: 25.12.2026",
            reply_markup=back_to_menu_keyboard()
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
            "Couldn't read that. Use DD.MM.YYYY\nExample: 25.12.2026",
            reply_markup=back_to_menu_keyboard()
        )
        return DATE_OTHER

    if d < tu.today():
        await update.message.reply_text("That's in the past. Try again.", reply_markup=back_to_menu_keyboard())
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
            "Type the time as HH:MM (24h)\nExample: 14:30",
            reply_markup=back_to_menu_keyboard()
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
            "Couldn't read that. Use HH:MM (24h)\nExample: 14:30",
            reply_markup=back_to_menu_keyboard()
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
        await update.message.reply_text("That's in the past. Try again.", reply_markup=back_to_menu_keyboard())
        return TIME_OTHER

    return await finish_time_selection(update, context, appointment_time)


async def add_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    contact = update.message.text.strip()

    if not contact.lstrip("-").isdigit():
        await update.message.reply_text(
            "That needs to be a numeric Telegram ID, not a username.\n\n"
            "The client gets theirs by sending /start to this bot.\n"
            "Send 0 to save without reminders.",
            reply_markup=back_to_menu_keyboard()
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
            reply_markup=back_to_menu_keyboard()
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
    await query.edit_message_text(
        home_text(update), parse_mode="HTML", reply_markup=main_menu_markup()
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Cancelled.", reply_markup=back_to_menu_keyboard())
    return ConversationHandler.END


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
        buttons.append([InlineKeyboardButton("Mark confirmed", callback_data=f"appt:status:{appt_id}:confirmed")])
    if status != "cancelled":
        buttons.append([InlineKeyboardButton("Mark cancelled", callback_data=f"appt:status:{appt_id}:cancelled")])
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
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🗑 Yes, delete", callback_data=f"appt:delete_confirm:{appt_id}"),
            InlineKeyboardButton("Keep it", callback_data=f"appt:delete_cancel:{appt_id}"),
        ]])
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
    state = (
        "A client is linked and will get the reminder."
        if linked else
        "Nobody has opened this link yet."
    )
    buttons = [[InlineKeyboardButton("📤 Send to client", url=share_url(link, client_text))]]
    if linked:
        buttons.append([InlineKeyboardButton(
            "♻️ Unlink and make a new link", callback_data=f"appt:relink:{appt_id}")])
    buttons.append([InlineKeyboardButton("« Back", callback_data=f"appt:view:{appt_id}")])
    buttons.append([InlineKeyboardButton("« Back to menu", callback_data="menu:home")])

    await query.edit_message_text(
        f"<b>Invite link — {html.escape(name)}</b>\n{DIVIDER}\n"
        f"{state}\n\n<code>{html.escape(link)}</code>\n\n"
        "Tap Send to client, or forward the QR message below.",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(buttons)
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
        parse_mode="HTML", reply_markup=markup
    )


# ---------- reminders ----------

def reminder_keyboard(appointment_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Confirm", callback_data=f"rem:confirm:{appointment_id}"),
        InlineKeyboardButton("❌ Cancel", callback_data=f"rem:cancel_ask:{appointment_id}"),
    ]])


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
                reply_markup=reminder_keyboard(appt_id)
            )
        except TelegramError as e:
            logger.warning(f"Could not send reminder for #{appt_id} to {contact}: {e}")
            await context.bot.send_message(
                chat_id=OWNER_ID,
                text=(
                    f"⚠️ Couldn't reach {html.escape(name)} for #{appt_id} "
                    f"({html.escape(service or '')}, {when}).\n"
                    "They may not have started the bot yet."
                ),
                parse_mode="HTML"
            )
        db.mark_reminder_sent(appt_id)

    # Appointments inside the 24h window whose invite link was never opened:
    # tell the owner once. If the client links later, link_client() re-arms the reminder.
    for appt_id, name, service, time_str in db.get_unlinked_due():
        when = tu.to_local(time_str).strftime("%d.%m.%Y at %H:%M")
        await context.bot.send_message(
            chat_id=OWNER_ID,
            text=(
                f"⚠️ No reminder sent for #{appt_id}: {html.escape(name)} has not opened "
                f"the invite link yet ({html.escape(service or '')}, {when}).\n"
                "Send the link again or contact the client directly."
            ),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("🔗 Invite link", callback_data=f"appt:invite:{appt_id}")
            ]])
        )
        db.mark_reminder_sent(appt_id)


def schedule_undo_expiry(context: ContextTypes.DEFAULT_TYPE, appt_id, chat_id, message_id):
    context.job_queue.run_once(
        _expire_undo, UNDO_WINDOW_SECONDS, data=(appt_id, chat_id, message_id)
    )


async def _expire_undo(context: ContextTypes.DEFAULT_TYPE):
    appt_id, chat_id, message_id = context.job.data
    appt = db.get_appointment(appt_id)
    if not appt or appt[5] == "pending":
        return  # already undone, or changed since — leave the message alone
    try:
        await context.bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id, reply_markup=None)
    except TelegramError:
        pass


async def rem_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.answer()
        await query.edit_message_text("This appointment no longer exists.")
        return

    _, name, contact, service, time_str, status = appt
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
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Undo", callback_data=f"rem:undo:{appt_id}")]])
    )
    await context.bot.send_message(
        chat_id=OWNER_ID,
        text=f"✅ {name_esc} confirmed #{appt_id} — {service_esc}, {when}.",
        parse_mode="HTML"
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
    if status != "pending":
        await query.answer("Already updated.", show_alert=True)
        return
    await query.answer()

    when = tu.to_local(time_str).strftime("%d.%m.%Y at %H:%M")
    await query.edit_message_text(
        f"<b>Cancel this appointment?</b>\n{DIVIDER}\n{html.escape(service or '')} on {when}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("Yes, cancel", callback_data=f"rem:cancel_yes:{appt_id}"),
            InlineKeyboardButton("No, go back", callback_data=f"rem:cancel_no:{appt_id}"),
        ]])
    )


async def rem_cancel_no(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    appt_id = int(query.data.split(":")[2])
    appt = db.get_appointment(appt_id)
    if not appt:
        await query.edit_message_text("This appointment no longer exists.")
        return

    _, name, contact, service, time_str, status = appt
    when = tu.to_local(time_str).strftime("%d.%m.%Y at %H:%M")
    await query.edit_message_text(
        f"<b>Reminder</b>\n{DIVIDER}\n{html.escape(service or '')} appointment\n{when}\n\n"
        "Please confirm or cancel.",
        parse_mode="HTML",
        reply_markup=reminder_keyboard(appt_id)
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
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Undo", callback_data=f"rem:undo:{appt_id}")]])
    )
    await context.bot.send_message(
        chat_id=OWNER_ID,
        text=f"❌ CANCELLED: {name_esc} cancelled #{appt_id} — {service_esc}, {when}.",
        parse_mode="HTML"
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
    if status not in ("confirmed", "cancelled"):
        await query.answer("Nothing to undo.", show_alert=True)
        return
    await query.answer()

    was = status
    db.update_status(appt_id, "pending")
    when = tu.to_local(time_str).strftime("%d.%m.%Y at %H:%M")
    service_esc, name_esc = html.escape(service or ""), html.escape(name)

    await query.edit_message_text(
        f"<b>Reminder</b>\n{DIVIDER}\n{service_esc} appointment\n{when}\n\n"
        "Please confirm or cancel.",
        parse_mode="HTML",
        reply_markup=reminder_keyboard(appt_id)
    )
    verb = "confirmation" if was == "confirmed" else "cancellation"
    await context.bot.send_message(
        chat_id=OWNER_ID,
        text=f"↩️ {name_esc} undid their {verb} for #{appt_id} — {service_esc}, {when}. Back to pending.",
        parse_mode="HTML"
    )


# ---------- setup ----------

async def post_init(application: Application):
    await application.bot.set_my_commands([
        BotCommand("start", "Open the main menu"),
        BotCommand("add", "Add an appointment"),
        BotCommand("today", "Today's schedule"),
        BotCommand("tomorrow", "Tomorrow's schedule"),
        BotCommand("list", "Upcoming appointments"),
        BotCommand("cancel", "Abort current action"),
    ])


def build_application(token=None, builder=None):
    """Create the Application with every handler and the reminder job attached."""
    # A database from before UTC storage is converted inside init_db(), so the
    # zone from .env has to be known first.
    tu.set_zone(None)
    tu.set_zone((os.getenv("SALON_TIMEZONE") or "").strip() or None)
    db.init_db()
    load_timezone()
    builder = builder or Application.builder()
    app = builder.token(token or BOT_TOKEN).post_init(post_init).build()

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("add", add_start),
            CallbackQueryHandler(add_start, pattern="^menu:add$"),
            CallbackQueryHandler(add_start, pattern="^add:another$"),
            CallbackQueryHandler(reschedule_start, pattern=r"^appt:reschedule:\d+$"),
            MessageHandler(filters.Regex(ADD_PATTERN), add_start),
            CallbackQueryHandler(cb_tz_other, pattern="^tz:other$"),
        ],
        states={
            NAME: [MessageHandler(TEXT_INPUT_FILTER, add_name)],
            SERVICE: [CallbackQueryHandler(service_chosen, pattern=r"^svc:")],
            SERVICE_OTHER: [MessageHandler(TEXT_INPUT_FILTER, service_typed)],
            DATE_STEP: [CallbackQueryHandler(date_chosen, pattern=r"^date:")],
            DATE_OTHER: [MessageHandler(TEXT_INPUT_FILTER, date_typed)],
            TIME_STEP: [CallbackQueryHandler(time_chosen, pattern=r"^time:")],
            TIME_OTHER: [MessageHandler(TEXT_INPUT_FILTER, time_typed)],
            CONTACT_CHOICE: [CallbackQueryHandler(contact_chosen, pattern=r"^contact:(link|id|none|reuse)$")],
            CONTACT: [MessageHandler(TEXT_INPUT_FILTER, add_contact)],
            TZ_INPUT: [
                MessageHandler(TEXT_INPUT_FILTER, tz_typed),
                CallbackQueryHandler(cb_settings_from_tz, pattern="^menu:settings$"),
                CallbackQueryHandler(cb_tz_set, pattern=TZ_SET_PATTERN),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel),
            CallbackQueryHandler(show_home, pattern="^menu:home$"),
            MessageHandler(filters.Regex(ADD_PATTERN), add_start),
            MessageHandler(filters.Regex(NAV_PATTERN), reply_keyboard_dispatch),
        ],
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("today", today))
    app.add_handler(CommandHandler("tomorrow", tomorrow))
    app.add_handler(CommandHandler("list", list_upcoming))
    app.add_handler(CommandHandler("delete", delete))
    app.add_handler(MessageHandler(filters.Regex(NAV_PATTERN), reply_keyboard_dispatch))

    app.add_handler(CallbackQueryHandler(show_home, pattern="^menu:home$"))
    app.add_handler(CallbackQueryHandler(cb_menu_today, pattern="^menu:today$"))
    app.add_handler(CallbackQueryHandler(cb_menu_tomorrow, pattern="^menu:tomorrow$"))
    app.add_handler(CallbackQueryHandler(cb_menu_upcoming, pattern="^menu:upcoming$"))
    app.add_handler(CallbackQueryHandler(cb_menu_manage, pattern="^menu:manage$"))
    app.add_handler(CallbackQueryHandler(cb_menu_settings, pattern="^menu:settings$"))
    app.add_handler(CallbackQueryHandler(cb_add_done, pattern="^add:done$"))
    app.add_handler(CallbackQueryHandler(cb_tz_menu, pattern="^tz:menu$"))
    app.add_handler(CallbackQueryHandler(cb_tz_set, pattern=TZ_SET_PATTERN))

    app.add_handler(CallbackQueryHandler(cb_appt_view, pattern=r"^appt:view:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_appt_edit, pattern=r"^appt:edit:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_appt_status, pattern=r"^appt:status:\d+:(confirmed|cancelled)$"))
    app.add_handler(CallbackQueryHandler(cb_appt_delete, pattern=r"^appt:delete:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_appt_delete_confirm, pattern=r"^appt:delete_confirm:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_appt_delete_cancel, pattern=r"^appt:delete_cancel:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_appt_invite, pattern=r"^appt:invite:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_appt_relink, pattern=r"^appt:relink:\d+$"))

    app.add_handler(CallbackQueryHandler(rem_confirm, pattern=r"^rem:confirm:\d+$"))
    app.add_handler(CallbackQueryHandler(rem_cancel_ask, pattern=r"^rem:cancel_ask:\d+$"))
    app.add_handler(CallbackQueryHandler(rem_cancel_yes, pattern=r"^rem:cancel_yes:\d+$"))
    app.add_handler(CallbackQueryHandler(rem_cancel_no, pattern=r"^rem:cancel_no:\d+$"))
    app.add_handler(CallbackQueryHandler(rem_undo, pattern=r"^rem:undo:\d+$"))

    app.job_queue.run_repeating(check_reminders, interval=300, first=10)
    return app


def main():
    app = build_application()
    print("Bot is running. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()

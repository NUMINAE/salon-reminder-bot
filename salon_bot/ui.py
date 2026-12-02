"""Texts, keyboards and constants shared by the handlers."""

import html
import logging
import re
from datetime import date, datetime, time, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, Update
from telegram.ext import (
    filters,
)

from salon_bot import config
from salon_bot import database as db
from salon_bot import timeutil as tu
from salon_bot.invites import reminder_status_line

logger = logging.getLogger(__name__)


# Conversation steps
(NAME, SERVICE, SERVICE_OTHER, DATE_STEP, DATE_OTHER, TIME_STEP, TIME_OTHER, CONTACT_CHOICE, CONTACT) = range(
    9
)
TZ_INPUT = 20  # Settings: typing a time zone name
TZ_SET_PATTERN = r"^tz:set:[A-Za-z0-9_+\-/]+$"

SERVICES = ["Haircut", "Colouring", "Manicure", "Pedicure", "Styling", "Treatment"]
DIVIDER = "──────────────────"
UNDO_WINDOW_SECONDS = 300  # how long the Undo button stays on a reminder response

# Persistent reply-keyboard labels (owner only)
BTN_ADD = "➕ Add"
BTN_TODAY = "📅 Today"
BTN_TOMORROW = "📆 Tomorrow"
BTN_UPCOMING = "📋 Upcoming"
BTN_SETTINGS = "⚙️ Settings"
NAV_LABELS = [BTN_TODAY, BTN_TOMORROW, BTN_UPCOMING, BTN_SETTINGS]
NAV_PATTERN = "^(" + "|".join(re.escape(label) for label in NAV_LABELS) + ")$"
ADD_PATTERN = f"^{re.escape(BTN_ADD)}$"
ALL_NAV_PATTERN = "^(" + "|".join(re.escape(label) for label in [BTN_ADD, *NAV_LABELS]) + ")$"

# Text-input states must not swallow taps on the persistent reply keyboard.
TEXT_INPUT_FILTER = filters.TEXT & ~filters.COMMAND & ~filters.Regex(ALL_NAV_PATTERN)


def owner_only(update: Update) -> bool:
    user = update.effective_user
    return user is not None and user.id == config.OWNER_ID


def status_mark(status):
    return "✅" if status == "confirmed" else "❌" if status == "cancelled" else "•"


def pad_esc(text, width):
    text = (text or "")[:width].ljust(width)
    return html.escape(text)


# ---------- keyboards ----------


def main_menu_markup():
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("➕ Add appointment", callback_data="menu:add")],
            [
                InlineKeyboardButton("Today", callback_data="menu:today"),
                InlineKeyboardButton("Tomorrow", callback_data="menu:tomorrow"),
            ],
            [InlineKeyboardButton("📋 Upcoming", callback_data="menu:upcoming")],
            [InlineKeyboardButton("⚙️ Settings", callback_data="menu:settings")],
        ]
    )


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
        rows.append(
            [InlineKeyboardButton(f"✅ Use {reuse_name[:20]}'s Telegram", callback_data="contact:reuse")]
        )
    rows.append([InlineKeyboardButton("🔗 Invite link (recommended)", callback_data="contact:link")])
    rows.append([InlineKeyboardButton("🔢 Enter Telegram ID", callback_data="contact:id")])
    rows.append([InlineKeyboardButton("Save without reminders", callback_data="contact:none")])
    rows.append([InlineKeyboardButton("« Back to menu", callback_data="menu:home")])
    return InlineKeyboardMarkup(rows)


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
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✏️ Edit", callback_data=f"appt:edit:{appt_id}"),
                InlineKeyboardButton("🗑 Delete", callback_data=f"appt:delete:{appt_id}"),
            ],
            [InlineKeyboardButton("🔗 Invite link", callback_data=f"appt:invite:{appt_id}")],
            [InlineKeyboardButton("« Back to menu", callback_data="menu:home")],
        ]
    )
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
        f"Owner ID: <code>{config.OWNER_ID}</code>\n"
        "Reminders: checked every 5 minutes, sent 24h before each appointment."
    )


def settings_markup():
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("🌍 Change time zone", callback_data="tz:menu")],
            [InlineKeyboardButton("« Back to menu", callback_data="menu:home")],
        ]
    )


def timezone_menu_markup():
    rows, row = [], []
    for zone in tu.COMMON_ZONES:
        mark = "✓ " if zone == tu.zone_name() else ""
        row.append(
            InlineKeyboardButton(mark + zone.split("/")[-1].replace("_", " "), callback_data=f"tz:set:{zone}")
        )
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("Type another…", callback_data="tz:other")])
    rows.append([InlineKeyboardButton("« Back to settings", callback_data="menu:settings")])
    return InlineKeyboardMarkup(rows)


def home_text(update: Update):
    user_id = update.effective_user.id if update.effective_user else ""
    text = (
        f"<b>Salon Reminder Bot</b>\n{DIVIDER}\n{salon_now_line()}\nYour Telegram ID: <code>{user_id}</code>"
    )
    if not tu.zone_name():
        text += "\n\n⚠️ Set your salon's time zone in Settings so reminders use the right clock."
    return text

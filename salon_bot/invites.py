"""Client invite links: tokens, links, the message for the client and the QR code."""

import logging
import secrets
from io import BytesIO
from urllib.parse import quote

import segno

logger = logging.getLogger(__name__)

INVITE_PREFIX = "inv-"  # /start payload prefix for client invite links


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

"""Invite links: the client links their Telegram account by opening a personal link."""

import re
import sqlite3
from datetime import datetime, timedelta
from types import SimpleNamespace

from conftest import BOT_USERNAME, OWNER, Chat

from salon_bot import database as db
from salon_bot import invites
from salon_bot.handlers import reminders

LINK_RE = re.compile(rf"https://t\.me/{BOT_USERNAME}\?start=inv-([A-Za-z0-9_-]+)")


async def book(owner, name="Anna", when=None, contact_choice="contact:link"):
    """Walk the owner's /add flow up to and including the reminder choice."""
    when = when or (datetime.now() + timedelta(days=3)).replace(hour=14, minute=0, second=0, microsecond=0)
    await owner.send("/add")
    await owner.send(name)
    await owner.tap("svc:Haircut")
    await owner.tap("date:other")
    await owner.send(when.strftime("%d.%m.%Y"))
    await owner.tap("time:other")
    await owner.send(when.strftime("%H:%M"))
    if contact_choice:
        await owner.tap(contact_choice)
    return when


def only_appointment():
    rows = db.get_upcoming()
    assert len(rows) == 1
    return rows[0]


def token_for(appt_id):
    return db.get_invite_token(appt_id)


async def run_reminder_job(app):
    await reminders.check_reminders(SimpleNamespace(bot=app.bot))


# ---------- owner side ----------


async def test_reminder_step_offers_invite_link_first(owner, api):
    await book(owner, contact_choice=None)
    labels = [b["text"] for b in api.last_buttons(OWNER)]
    assert labels[0].startswith("🔗 Invite link")
    assert any("Enter Telegram ID" in label for label in labels)
    assert any("Save without reminders" in label for label in labels)


async def test_invite_choice_saves_appointment_and_sends_link_and_qr(owner, api):
    await book(owner)
    appt_id, name, contact, service, _, status = only_appointment()
    assert (name, contact, service, status) == ("Anna", None, "Haircut", "pending")
    token = token_for(appt_id)
    assert token and len(token) >= 12

    summary = api.last_text(OWNER)
    assert "Appointment saved" in summary
    assert "Waiting for the client to open the invite link" in summary

    share = [b for b in api.last_buttons(OWNER) if "Send to client" in b["text"]]
    assert share and share[0]["url"].startswith("https://t.me/share/url?url=https%3A%2F%2Ft.me%2F")

    photos = api.sent("sendPhoto", OWNER)
    assert len(photos) == 1
    caption = photos[0]["caption"]
    assert LINK_RE.search(caption).group(1) == token
    assert "Hi Anna" in caption and "Haircut" in caption


async def test_start_payload_fits_telegram_limits(owner):
    await book(owner)
    payload = "inv-" + token_for(only_appointment()[0])
    assert len(payload) <= 64 and re.fullmatch(r"[A-Za-z0-9_-]+", payload)


async def test_qr_is_a_png():
    png = invites.invite_qr_png("https://t.me/SalonTestBot?start=inv-abc").read()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 500


async def test_manual_id_is_still_available(owner, api):
    await book(owner, contact_choice="contact:id")
    assert "Telegram user ID" in api.last_text(OWNER)
    await owner.send("not-a-number")
    assert "numeric Telegram ID" in api.last_text(OWNER)
    await owner.send("2000")
    assert only_appointment()[2] == "2000"
    assert "Reminders on: client linked" in api.last_text(OWNER)
    assert api.sent("sendPhoto") == []


async def test_save_without_reminders(owner, api):
    await book(owner, contact_choice="contact:none")
    appt_id, _, contact, *_ = only_appointment()
    assert contact == "0" and token_for(appt_id) is None
    assert "No reminders" in api.last_text(OWNER)
    assert api.sent("sendPhoto") == []


async def test_returning_client_can_be_reused_without_a_new_link(owner, client, api):
    await book(owner)
    await client.send("/start inv-" + token_for(only_appointment()[0]))
    api.clear()

    later = (datetime.now() + timedelta(days=10)).replace(hour=11, minute=30, second=0, microsecond=0)
    await book(owner, name="anna", when=later, contact_choice=None)
    assert "Use anna's Telegram" in api.last_buttons(OWNER)[0]["text"]
    await owner.tap("contact:reuse")
    assert [row[2] for row in db.get_upcoming()] == ["2000", "2000"]
    assert api.sent("sendPhoto") == []


async def test_reuse_button_hidden_for_unknown_client(owner, api):
    await book(owner, name="Somebody New", contact_choice=None)
    assert not any("Telegram" in b["text"] and "Use" in b["text"] for b in api.last_buttons(OWNER))


async def test_owner_can_reopen_the_link_from_the_card(owner, api):
    await book(owner)
    appt_id = only_appointment()[0]
    api.clear()
    await owner.tap(f"appt:view:{appt_id}")
    await owner.tap_label("Invite link")
    assert "Nobody has opened this link yet" in api.last_text(OWNER)
    assert LINK_RE.search(api.last_text(OWNER)).group(1) == token_for(appt_id)
    assert len(api.sent("sendPhoto", OWNER)) == 1


async def test_old_appointment_without_token_gets_one_on_demand(owner, api, app):
    when = datetime.now() + timedelta(days=2)
    appt_id = db.add_appointment("Legacy", "0", "Haircut", when)
    assert token_for(appt_id) is None
    await owner.tap(f"appt:invite:{appt_id}")
    assert token_for(appt_id)


async def test_unlink_replaces_the_link(owner, client, api):
    await book(owner)
    appt_id = only_appointment()[0]
    old = token_for(appt_id)
    await client.send("/start inv-" + old)
    await owner.tap(f"appt:invite:{appt_id}")
    await owner.tap_label("Unlink")
    assert only_appointment()[2] is None
    assert token_for(appt_id) != old

    api.clear()
    await client.send("/start inv-" + old)
    assert "no longer valid" in api.last_text(2000)


async def test_non_owner_cannot_use_owner_buttons(owner, client, api):
    await book(owner)
    appt_id = only_appointment()[0]
    api.clear()
    await client.tap(f"appt:invite:{appt_id}")
    await client.tap(f"appt:relink:{appt_id}")
    assert api.sent("sendPhoto") == [] and api.sent("editMessageText") == []


# ---------- client side ----------


async def test_client_opens_link_and_is_linked(owner, client, api):
    await book(owner)
    appt_id = only_appointment()[0]
    api.clear()

    await client.send("/start inv-" + token_for(appt_id))
    assert only_appointment()[2] == "2000"
    reply = api.last_text(2000)
    assert "You are linked" in reply and "Haircut" in reply and "24 hours before" in reply
    owner_note = api.last_text(OWNER)
    assert "Anna opened the invite link" in owner_note and f"#{appt_id}" in owner_note


async def test_opening_twice_is_harmless(owner, client, api):
    await book(owner)
    token = token_for(only_appointment()[0])
    await client.send("/start inv-" + token)
    api.clear()
    await client.send("/start inv-" + token)
    assert "already linked" in api.last_text(2000)
    assert api.sent("sendMessage", OWNER) == []


async def test_second_account_cannot_take_over_a_link(owner, client, app, api):
    await book(owner)
    token = token_for(only_appointment()[0])
    await client.send("/start inv-" + token)
    stranger = Chat(app, api, 3000, "Stranger")
    await stranger.send("/start inv-" + token)
    assert "already been used" in api.last_text(3000)
    assert only_appointment()[2] == "2000"


async def test_unknown_link(client, api):
    await client.send("/start inv-doesnotexist")
    assert "no longer valid" in api.last_text(2000)
    await client.send("/start inv-")
    assert "no longer valid" in api.last_text(2000)


async def test_link_for_cancelled_appointment(owner, client, api):
    await book(owner)
    appt_id = only_appointment()[0]
    db.update_status(appt_id, "cancelled")
    await client.send("/start inv-" + token_for(appt_id))
    assert "was cancelled" in api.last_text(2000)
    assert db.get_appointment(appt_id)[2] is None


async def test_link_for_past_appointment(client, api, app):
    appt_id = db.add_appointment(
        "Anna", None, "Haircut", datetime.now() - timedelta(hours=2), invite_token="pasttoken123"
    )
    await client.send("/start inv-pasttoken123")
    assert "already passed" in api.last_text(2000)
    assert db.get_appointment(appt_id)[2] is None


async def test_plain_start_for_a_stranger_points_to_the_invite_link(client, api):
    await client.send("/start")
    text = api.last_text(2000)
    assert "invite link" in text and "<code>2000</code>" in text


async def test_owner_start_still_opens_the_menu(owner, api):
    await owner.send("/start")
    assert any("Add appointment" in b["text"] for b in api.last_buttons(OWNER))


# ---------- reminders ----------


async def test_linked_client_gets_the_reminder_and_can_confirm(owner, client, app, api):
    soon = datetime.now() + timedelta(hours=3)
    await book(owner, when=soon)
    appt_id = only_appointment()[0]
    await client.send("/start inv-" + token_for(appt_id))
    assert "in a few minutes" in api.last_text(2000)
    api.clear()

    await run_reminder_job(app)
    reminder = api.sent("sendMessage", 2000)
    assert len(reminder) == 1 and "Reminder" in reminder[0]["text"]

    await client.tap_label("Confirm")
    assert db.get_appointment(appt_id)[5] == "confirmed"
    assert f"confirmed #{appt_id}" in api.last_text(OWNER)

    api.clear()
    await run_reminder_job(app)
    assert api.calls == []  # never sent twice


async def test_unopened_link_warns_owner_once_then_late_link_still_gets_reminder(owner, client, app, api):
    await book(owner, when=datetime.now() + timedelta(hours=5))
    appt_id = only_appointment()[0]
    api.clear()

    await run_reminder_job(app)
    warning = api.sent("sendMessage", OWNER)
    assert len(warning) == 1 and "has not opened the invite link" in warning[0]["text"]
    assert api.sent("sendMessage", 2000) == []
    assert api.last_buttons(OWNER)[0]["callback_data"] == f"appt:invite:{appt_id}"

    api.clear()
    await run_reminder_job(app)
    assert api.calls == []  # warned once, not every 5 minutes

    await client.send("/start inv-" + token_for(appt_id))
    api.clear()
    await run_reminder_job(app)
    assert len(api.sent("sendMessage", 2000)) == 1


async def test_far_future_unopened_link_is_left_alone(owner, app, api):
    await book(owner)
    api.clear()
    await run_reminder_job(app)
    assert api.calls == []


async def test_undeliverable_reminder_still_tells_the_owner(owner, app, api):
    await book(owner, when=datetime.now() + timedelta(hours=4), contact_choice="contact:id")
    await owner.send("2000")
    api.unreachable.add(2000)
    api.clear()
    await run_reminder_job(app)
    assert "Couldn't reach Anna" in api.last_text(OWNER)


# ---------- database ----------


def test_existing_database_is_upgraded_in_place(tmp_path, monkeypatch):
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute("""
        CREATE TABLE appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT, client_name TEXT NOT NULL,
            client_contact TEXT, service TEXT, appointment_time TEXT NOT NULL,
            status TEXT DEFAULT 'pending', reminder_sent INTEGER DEFAULT 0, created_at TEXT)
    """)
    conn.execute(
        "INSERT INTO appointments (client_name, client_contact, service, appointment_time) "
        "VALUES ('Old', '555', 'Haircut', '2030-01-01T10:00:00')"
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(db, "DB_NAME", path)
    db.init_db()
    db.init_db()  # running it again must be safe
    assert db.get_appointment(1)[1:3] == ("Old", "555")
    assert db.get_invite_token(1) is None
    db.set_invite_token(1, "tok")
    assert db.get_appointment_by_token("tok")[0] == 1


def test_tokens_are_unique_and_unguessable_enough():
    tokens = {invites.new_invite_token() for _ in range(2000)}
    assert len(tokens) == 2000
    assert all(len(t) == 12 for t in tokens)

"""The owner's booking flow, menus and appointment cards, and the client's reminder buttons."""

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from conftest import OWNER, Chat

from salon_bot import database as db
from salon_bot import timeutil as tu
from salon_bot import ui
from salon_bot.handlers import reminders

UTC = UTC
CLIENT = 2000


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch, app):
    """Tue 1 Dec 2026, 12:00 in Yerevan."""
    state = SimpleNamespace(now=datetime(2026, 12, 1, 8, 0, tzinfo=UTC))
    monkeypatch.setattr(tu, "_clock", lambda: state.now)
    tu.set_zone("Asia/Yerevan")
    return state


def appt(appt_id=1):
    return db.get_appointment(appt_id)


def local(appt_id=1):
    return tu.to_local(appt(appt_id)[4]).strftime("%d.%m.%Y %H:%M")


def alerts(api):
    return [p.get("text") for p in api.sent("answerCallbackQuery") if p.get("text")]


async def book(owner, name="Anna", service="svc:Haircut", day="02.12.2026", at="14:00", contact="2000"):
    await owner.send("/add")
    await owner.send(name)
    await owner.tap(service)
    await owner.tap("date:other")
    await owner.send(day)
    await owner.tap("time:other")
    await owner.send(at)
    await owner.tap("contact:id")
    await owner.send(contact)


async def remind(app):
    await reminders.check_reminders(SimpleNamespace(bot=app.bot))


# ---------- booking flow ----------


async def test_book_with_the_picker_buttons(owner, api):
    await owner.send("/add")
    assert "Client name?" in api.last_text(OWNER)
    await owner.send("Lilit")
    await owner.tap("svc:Manicure")
    labels = [b["callback_data"] for b in api.last_buttons(OWNER)]
    assert "date:2026-12-01" in labels and "date:2026-12-02" in labels
    await owner.tap("date:2026-12-02")
    times = [b["callback_data"] for b in api.last_buttons(OWNER) if b["callback_data"].startswith("time:")]
    assert "time:10:00" in times and "time:other" in times
    await owner.tap("time:10:00")
    await owner.tap("contact:none")
    row = appt()
    assert (row[1], row[3], row[5]) == ("Lilit", "Manicure", "pending")
    assert local() == "02.12.2026 10:00"


async def test_typed_service(owner, api):
    await owner.send("/add")
    await owner.send("Anna")
    await owner.tap("svc:other")
    assert "Type the service name" in api.last_text(OWNER)
    await owner.send("Keratin treatment")
    await owner.tap("date:other")
    await owner.send("02.12.2026")
    await owner.tap("time:other")
    await owner.send("15:30")
    await owner.tap("contact:none")
    assert appt()[3] == "Keratin treatment"


async def test_bad_and_past_dates_are_refused(owner, api):
    await owner.send("/add")
    await owner.send("Anna")
    await owner.tap("svc:Haircut")
    await owner.tap("date:other")
    await owner.send("2026-12-02")
    assert "Couldn't read that" in api.last_text(OWNER)
    await owner.send("30.11.2026")
    assert "in the past" in api.last_text(OWNER)
    await owner.send("01.12.2026")
    assert "Time" in api.last_text(OWNER)


async def test_bad_and_past_times_are_refused(owner, api):
    await owner.send("/add")
    await owner.send("Anna")
    await owner.tap("svc:Haircut")
    await owner.tap("date:2026-12-01")
    await owner.tap("time:10:00")  # 10:00 today has passed (it is 12:00)
    assert "That time has already passed." in alerts(api)
    await owner.tap("time:other")
    await owner.send("25:99")
    assert "Couldn't read that" in api.last_text(OWNER)
    await owner.send("11:59")
    assert "in the past" in api.last_text(OWNER)
    await owner.send("12:30")
    assert "Reminders" in api.last_text(OWNER)


async def test_cancel_and_back_to_menu_end_the_flow(owner, api):
    await owner.send("/add")
    await owner.send("/cancel")
    assert api.last_text(OWNER) == "Cancelled."
    await owner.send("Some text")  # no longer read as a client name
    assert api.last_text(OWNER) == "Cancelled."

    await owner.send("/add")
    await owner.tap("menu:home")
    assert "Salon Reminder Bot" in api.last_text(OWNER)
    assert db.get_upcoming() == []


async def test_pinned_keyboard_works_during_the_flow(owner, api):
    await book(owner, day="01.12.2026", at="16:00")
    await owner.send("/add")
    await owner.send(ui.BTN_TODAY)  # not taken as the client's name
    assert "Anna" in api.last_text(OWNER) and "16:00" in api.last_text(OWNER)
    await owner.send(ui.BTN_ADD)
    assert "Client name?" in api.last_text(OWNER)


async def test_add_another_and_done(owner, api):
    await book(owner)
    await owner.tap("add:another")
    assert "Client name?" in api.last_text(OWNER)
    await owner.send("/cancel")
    await book(owner, name="Davit", at="16:00")
    await owner.tap("add:done")
    assert "Salon Reminder Bot" in api.last_text(OWNER)
    assert len(db.get_upcoming()) == 2


async def test_clients_cannot_book(client, api):
    await client.send("/add")
    await client.send("Anna")
    assert db.get_upcoming() == []
    assert api.sent("sendMessage", CLIENT) == []


# ---------- menus and lists ----------


async def test_today_tomorrow_and_upcoming(owner, api):
    await book(owner, name="Tess", day="01.12.2026", at="17:00")
    await book(owner, name="Tomas", day="02.12.2026", at="11:00")
    await book(owner, name="Lara", day="09.12.2026", at="10:00")

    for show in ("/today", "menu:today", ui.BTN_TODAY):
        await (owner.tap(show) if show.startswith("menu:") else owner.send(show))
        text = api.last_text(OWNER)
        assert "Tess" in text and "Tomas" not in text
    for show in ("/tomorrow", "menu:tomorrow", ui.BTN_TOMORROW):
        await (owner.tap(show) if show.startswith("menu:") else owner.send(show))
        text = api.last_text(OWNER)
        assert "Tomas" in text and "Tess" not in text
    for show in ("/list", "menu:upcoming", ui.BTN_UPCOMING):
        await (owner.tap(show) if show.startswith("menu:") else owner.send(show))
        text = api.last_text(OWNER)
        assert all(n in text for n in ("Tess", "Tomas", "Lara"))


async def test_names_are_escaped_in_lists(owner, api):
    await book(owner, name="<b>Ann</b>", day="01.12.2026", at="17:00")
    await owner.send("/today")
    assert "&lt;b&gt;Ann" in api.last_text(OWNER)


async def test_manage_lists_each_appointment(owner, api):
    await owner.tap("menu:manage")
    assert "Nothing to manage" in api.last_text(OWNER)
    await book(owner)
    await book(owner, name="Davit", at="16:00")
    await owner.tap("menu:manage")
    assert [b["text"] for b in api.last_buttons(OWNER)][:2] == ["#1", "#2"]
    await owner.tap("appt:view:2")
    assert "Davit" in api.last_text(OWNER)


async def test_settings_from_the_menu_and_pinned_keyboard(owner, api):
    await owner.tap("menu:settings")
    assert "Asia/Yerevan" in api.last_text(OWNER)
    await owner.send(ui.BTN_SETTINGS)
    assert "Owner ID" in api.last_text(OWNER)


async def test_menus_ignore_clients(client, api):
    for cmd in ("/today", "/tomorrow", "/list", "/delete 1", ui.BTN_TODAY):
        await client.send(cmd)
    for data in ("menu:today", "menu:tomorrow", "menu:upcoming", "menu:manage", "menu:settings"):
        await client.tap(data)
    assert api.sent("sendMessage", CLIENT) == [] and api.sent("editMessageText", CLIENT) == []


# ---------- appointment card ----------


async def test_edit_status_from_the_card(owner, api):
    await book(owner)
    await owner.tap("appt:edit:1")
    labels = [b["text"] for b in api.last_buttons(OWNER)]
    assert "Mark confirmed" in labels and "Mark cancelled" in labels
    await owner.tap("appt:status:1:confirmed")
    assert appt()[5] == "confirmed" and "Confirmed" in api.last_text(OWNER)
    await owner.tap("appt:edit:1")
    assert "Mark confirmed" not in [b["text"] for b in api.last_buttons(OWNER)]


async def test_reschedule_moves_the_time_and_rearms_the_reminder(owner, app, api):
    await book(owner, day="01.12.2026", at="20:00")
    await remind(app)
    assert db.get_appointments_needing_reminder() == []
    await owner.tap("appt:reschedule:1")
    assert "Pick a new date" in api.last_text(OWNER)
    await owner.tap("date:other")
    await owner.send("03.12.2026")
    await owner.tap("time:other")
    await owner.send("09:30")
    assert "Rescheduled" in api.last_text(OWNER)
    assert local() == "03.12.2026 09:30"
    assert appt()[1] == "Anna"  # same appointment, nothing else changed


async def test_delete_asks_first(owner, api):
    await book(owner)
    await owner.tap("appt:delete:1")
    assert "can't be undone" in api.last_text(OWNER)
    await owner.tap("appt:delete_cancel:1")
    assert appt() is not None and "Anna" in api.last_text(OWNER)
    await owner.tap("appt:delete:1")
    await owner.tap("appt:delete_confirm:1")
    assert appt() is None and "Deleted #1" in api.last_text(OWNER)
    for data in ("appt:view:1", "appt:edit:1", "appt:delete:1", "appt:invite:1", "appt:reschedule:1"):
        await owner.tap(data)
        assert "no longer exists" in api.last_text(OWNER)


async def test_delete_command(owner, api):
    await owner.send("/delete")
    assert api.last_text(OWNER) == "Usage: /delete 3"
    await owner.send("/delete abc")
    assert api.last_text(OWNER) == "That's not a valid ID."
    await book(owner)
    await owner.send("/delete 1")
    assert appt() is None


async def test_card_buttons_ignore_clients(owner, client, api):
    await book(owner)
    api.clear()
    for data in (
        "appt:view:1",
        "appt:edit:1",
        "appt:status:1:cancelled",
        "appt:delete:1",
        "appt:delete_confirm:1",
        "appt:delete_cancel:1",
        "appt:reschedule:1",
    ):
        await client.tap(data)
    assert appt() is not None and appt()[5] == "pending"
    assert api.sent("editMessageText") == [] and api.sent("sendMessage") == []


# ---------- reminders and the client's buttons ----------


async def booked_and_reminded(owner, app, api, fixed_clock):
    await book(owner, day="02.12.2026", at="11:00")
    await remind(app)
    message = api.sent("sendMessage", CLIENT)
    assert (
        len(message) == 1 and "Reminder" in message[0]["text"] and "02.12.2026 at 11:00" in message[0]["text"]
    )
    api.clear()


async def test_reminder_only_inside_24_hours(owner, app, api, fixed_clock):
    await book(owner, day="02.12.2026", at="13:00")  # 25 hours away
    await remind(app)
    assert api.sent("sendMessage", CLIENT) == []
    fixed_clock.now += timedelta(hours=1, minutes=5)
    await remind(app)
    assert len(api.sent("sendMessage", CLIENT)) == 1


async def test_cancelled_and_no_reminder_appointments_are_skipped(owner, app, api):
    await book(owner, day="02.12.2026", at="10:00")
    await owner.tap("appt:status:1:cancelled")
    await owner.send("/add")
    await owner.send("Davit")
    await owner.tap("svc:Haircut")
    await owner.tap("date:2026-12-02")
    await owner.tap("time:10:00")
    await owner.tap("contact:none")
    api.clear()
    await remind(app)
    assert api.calls == []


async def test_client_confirms(owner, client, app, api, fixed_clock):
    await booked_and_reminded(owner, app, api, fixed_clock)
    await client.tap("rem:confirm:1")
    assert appt()[5] == "confirmed"
    assert "Confirmed" in api.last_text(CLIENT)
    assert "Anna confirmed #1" in api.last_text(OWNER)
    await client.tap("rem:confirm:1")
    assert "Already updated." in alerts(api)


async def test_client_cancels_after_a_second_thought(owner, client, app, api, fixed_clock):
    await booked_and_reminded(owner, app, api, fixed_clock)
    await client.tap("rem:cancel_ask:1")
    assert "Cancel this appointment?" in api.last_text(CLIENT)
    await client.tap("rem:cancel_no:1")
    assert "Please confirm or cancel" in api.last_text(CLIENT) and appt()[5] == "pending"
    await client.tap("rem:cancel_ask:1")
    await client.tap("rem:cancel_yes:1")
    assert appt()[5] == "cancelled"
    assert "Cancelled" in api.last_text(CLIENT) and "cancelled #1" in api.last_text(OWNER)


async def test_undo_puts_it_back_to_pending(owner, client, app, api, fixed_clock):
    await booked_and_reminded(owner, app, api, fixed_clock)
    await client.tap("rem:confirm:1")
    await client.tap("rem:undo:1")
    assert appt()[5] == "pending"
    assert "undid their confirmation" in api.last_text(OWNER)
    await client.tap("rem:undo:1")
    assert "Nothing to undo." in alerts(api)
    await client.tap("rem:cancel_ask:1")
    await client.tap("rem:cancel_yes:1")
    await client.tap("rem:undo:1")
    assert appt()[5] == "pending" and "undid their cancellation" in api.last_text(OWNER)


async def test_undo_button_expires(owner, client, app, api, fixed_clock):
    await booked_and_reminded(owner, app, api, fixed_clock)
    await client.tap("rem:confirm:1")
    expire = SimpleNamespace(job=SimpleNamespace(data=(1, CLIENT, 777)), bot=app.bot)
    await reminders._expire_undo(expire)
    removed = api.sent("editMessageReplyMarkup", CLIENT)
    assert len(removed) == 1 and "reply_markup" not in removed[0]

    api.clear()
    await client.tap("rem:undo:1")  # undone before the window closed
    await reminders._expire_undo(expire)
    assert api.sent("editMessageReplyMarkup") == []


async def test_only_the_appointment_client_can_press_reminder_buttons(owner, client, app, api, fixed_clock):
    await booked_and_reminded(owner, app, api, fixed_clock)
    stranger = Chat(app, api, 3000, "Stranger")
    for data in ("rem:confirm:1", "rem:cancel_ask:1", "rem:cancel_yes:1", "rem:cancel_no:1"):
        await stranger.tap(data)
    await owner.tap("rem:cancel_yes:1")
    assert appt()[5] == "pending"
    assert alerts(api).count("This reminder is for someone else.") == 5
    assert api.sent("editMessageText") == [] and api.sent("sendMessage") == []

    await client.tap("rem:confirm:1")
    await stranger.tap("rem:undo:1")
    assert appt()[5] == "confirmed"


async def test_buttons_on_a_deleted_appointment(owner, client, app, api, fixed_clock):
    await booked_and_reminded(owner, app, api, fixed_clock)
    db.delete_appointment(1)
    for data in ("rem:confirm:1", "rem:cancel_ask:1", "rem:cancel_no:1", "rem:cancel_yes:1", "rem:undo:1"):
        await client.tap(data)
        assert "no longer exists" in api.last_text(CLIENT)


# ---------- small pieces ----------


def test_owner_ids_are_compared_as_numbers(monkeypatch):
    from salon_bot import config

    monkeypatch.setattr(config, "OWNER_ID", 5)
    assert ui.owner_only(SimpleNamespace(effective_user=SimpleNamespace(id=5)))
    assert not ui.owner_only(SimpleNamespace(effective_user=SimpleNamespace(id=6)))


def test_config_check_names_what_is_missing(monkeypatch):
    from salon_bot import config

    monkeypatch.setattr(config, "BOT_TOKEN", None)
    monkeypatch.setattr(config, "OWNER_ID", 0)
    with pytest.raises(SystemExit, match="BOT_TOKEN, OWNER_ID"):
        config.check()


def test_date_picker_starts_today():
    first = ui.date_picker_keyboard().inline_keyboard[0][0]
    assert first.callback_data == f"date:{tu.today().isoformat()}"
    assert tu.today() == date(2026, 12, 1)

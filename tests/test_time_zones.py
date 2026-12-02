"""Time zones: times are stored in UTC and shown in the salon's own zone."""

import sqlite3
from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from conftest import OWNER, FakeTelegram
from telegram.ext import Application

from salon_bot import database as db
from salon_bot import timeutil as tu
from salon_bot import ui
from salon_bot.app import build_application
from salon_bot.handlers import reminders, settings

UTC = UTC


@pytest.fixture
def clock(monkeypatch):
    """A clock the test can set. Starts on Tue 1 Dec 2026, 08:00 UTC (12:00 in Yerevan)."""
    state = SimpleNamespace(now=datetime(2026, 12, 1, 8, 0, tzinfo=UTC))
    monkeypatch.setattr(tu, "_clock", lambda: state.now)
    return state


@pytest.fixture
def server_in_los_angeles(monkeypatch):
    """Pretend the bot is hosted on a server whose own clock is in another zone.

    Works on Windows, macOS and Linux: the bot's server-clock fallback is pointed
    at Los Angeles instead of changing the real system zone.
    """
    monkeypatch.setattr(tu, "_server_zone", ZoneInfo("America/Los_Angeles"))


@pytest.fixture
def yerevan(app):
    assert settings.apply_timezone("Asia/Yerevan") == 0


def stored_time(appt_id=1):
    conn = sqlite3.connect(db.DB_NAME)
    value = conn.execute("SELECT appointment_time FROM appointments WHERE id = ?", (appt_id,)).fetchone()[0]
    conn.close()
    return value


async def book(owner, day="02.12.2026", at="14:00", name="Anna"):
    await owner.send("/add")
    await owner.send(name)
    await owner.tap("svc:Haircut")
    await owner.tap("date:other")
    await owner.send(day)
    await owner.tap("time:other")
    await owner.send(at)
    await owner.tap("contact:id")
    await owner.send("2000")


async def run_reminder_job(app):
    await reminders.check_reminders(SimpleNamespace(bot=app.bot))


# ---------- storage and display ----------


async def test_typed_time_is_salon_time_and_stored_as_utc(owner, api, clock, yerevan, server_in_los_angeles):
    await book(owner)  # 14:00 in Yerevan is 10:00 UTC
    assert stored_time() == "2026-12-02T10:00:00+00:00"
    assert "Wed 02 Dec, 14:00" in api.last_text(OWNER)


async def test_reminder_goes_out_24h_before_whatever_the_server_clock_says(
    owner, client, app, api, clock, yerevan, server_in_los_angeles
):
    await book(owner)
    api.clear()

    clock.now = datetime(2026, 12, 1, 9, 55, tzinfo=UTC)  # 24h05m before
    await run_reminder_job(app)
    assert api.calls == []

    clock.now = datetime(2026, 12, 1, 10, 1, tzinfo=UTC)  # 23h59m before
    await run_reminder_job(app)
    reminder = api.sent("sendMessage", 2000)
    assert len(reminder) == 1
    assert "02.12.2026 at 14:00" in reminder[0]["text"]  # the salon's clock, not the server's


async def test_today_and_tomorrow_follow_the_salon_calendar(owner, api, clock, yerevan):
    await book(owner, day="02.12.2026", at="10:00", name="Early")
    await book(owner, day="03.12.2026", at="09:30", name="Next")

    clock.now = datetime(2026, 12, 1, 21, 30, tzinfo=UTC)  # already 01:30 on 2 Dec in Yerevan
    await owner.send("/today")
    assert "10:00" in api.last_text(OWNER) and "Early" in api.last_text(OWNER)
    assert "Next" not in api.last_text(OWNER)
    await owner.send("/tomorrow")
    assert "09:30" in api.last_text(OWNER) and "Next" in api.last_text(OWNER)


async def test_date_buttons_start_from_the_salon_date(owner, api, clock, yerevan):
    clock.now = datetime(2026, 12, 1, 21, 30, tzinfo=UTC)  # 2 Dec in Yerevan
    await owner.send("/add")
    await owner.send("Anna")
    await owner.tap("svc:Haircut")
    assert api.last_buttons(OWNER)[0]["callback_data"] == "date:2026-12-02"


async def test_past_time_is_judged_on_the_salon_clock(owner, api, clock, yerevan):
    # 12:00 in Yerevan right now. 11:30 today has passed, 12:30 has not.
    await owner.send("/add")
    await owner.send("Anna")
    await owner.tap("svc:Haircut")
    await owner.tap("date:2026-12-01")
    await owner.tap("time:other")
    await owner.send("11:30")
    assert "in the past" in api.last_text(OWNER)
    await owner.send("12:30")
    assert "Reminders" in api.last_text(OWNER)


async def test_daylight_saving_change_is_handled(owner, client, app, api, clock):
    settings.apply_timezone("Europe/Berlin")
    clock.now = datetime(2027, 3, 20, 9, 0, tzinfo=UTC)
    await book(owner, day="28.03.2027", at="15:00")  # clocks go forward that morning: UTC+2
    assert stored_time() == "2027-03-28T13:00:00+00:00"
    api.clear()

    clock.now = datetime(2027, 3, 27, 13, 1, tzinfo=UTC)  # 14:01 the day before, still UTC+1
    await run_reminder_job(app)
    assert "28.03.2027 at 15:00" in api.sent("sendMessage", 2000)[0]["text"]


# ---------- the setting ----------


async def test_settings_show_zone_and_salon_time(owner, api, clock, yerevan):
    await owner.send(ui.BTN_SETTINGS)
    text = api.last_text(OWNER)
    assert "Asia/Yerevan" in text and "UTC+04:00" in text and "Tue 01 Dec, 12:00" in text
    assert any("Change time zone" in b["text"] for b in api.last_buttons(OWNER))


async def test_owner_is_nudged_until_a_zone_is_set(owner, api, clock):
    await owner.send("/start")
    home = [p["text"] for p in api.sent("sendMessage", OWNER)][0]
    assert "Set your salon's time zone" in home
    settings.apply_timezone("Asia/Yerevan")
    api.clear()
    await owner.send("/start")
    home = [p["text"] for p in api.sent("sendMessage", OWNER)][0]
    assert "Set your salon's time zone" not in home and "12:00" in home


async def test_pick_zone_from_buttons(owner, api, clock):
    await owner.tap("menu:settings")
    await owner.tap_label("Change time zone")
    labels = [b["text"] for b in api.last_buttons(OWNER)]
    assert "Yerevan" in labels and "Type another…" in labels
    await owner.tap("tz:set:Asia/Dubai")
    assert tu.zone_name() == "Asia/Dubai" and db.get_setting("timezone") == "Asia/Dubai"
    assert "Time zone saved" in api.last_text(OWNER)


async def test_type_a_city(owner, api, clock):
    await owner.tap("tz:other")
    await owner.send("lisbon")
    assert tu.zone_name() == "Europe/Lisbon"
    assert "Europe/Lisbon" in api.last_text(OWNER)


async def test_typed_name_with_several_matches_asks_which(owner, api, clock):
    await owner.tap("tz:other")
    await owner.send("san")
    assert api.last_text(OWNER) == "Which one?"
    choice = api.last_buttons(OWNER)[0]
    await owner.tap(choice["callback_data"])
    assert tu.zone_name() == choice["text"]


async def test_typed_nonsense_is_rejected_and_can_be_retried(owner, api, clock):
    await owner.tap("tz:other")
    await owner.send("Atlantis")
    assert "Couldn't find" in api.last_text(OWNER) and tu.zone_name() is None
    await owner.send("Asia/Almaty")
    assert tu.zone_name() == "Asia/Almaty"


async def test_leaving_the_typing_step_does_not_swallow_later_messages(owner, api, clock):
    await owner.tap("tz:other")
    await owner.tap("menu:settings")
    assert "Settings" in api.last_text(OWNER)
    await owner.send("/add")
    await owner.send("Yerevan")  # this is a client name now, not a time zone
    assert "Service" in api.last_text(OWNER) and tu.zone_name() is None


async def test_unknown_zone_in_button_data_changes_nothing(owner, api, clock, yerevan):
    await owner.tap("tz:set:Nowhere/Land")
    assert tu.zone_name() == "Asia/Yerevan"


async def test_clients_cannot_change_the_zone(client, api, clock, yerevan):
    await client.tap("tz:set:Asia/Dubai")
    await client.tap("tz:menu")
    await client.tap("tz:other")
    await client.send("Dubai")
    assert tu.zone_name() == "Asia/Yerevan"


async def test_changing_zone_keeps_appointment_clock_times(owner, api, clock, yerevan):
    await book(owner)  # 14:00 Yerevan
    await owner.tap("tz:set:Europe/Berlin")
    assert "1 upcoming appointment keeps its clock time" in api.last_text(OWNER)
    assert stored_time() == "2026-12-02T13:00:00+00:00"  # 14:00 Berlin
    await owner.send("/list")
    assert "02.12 14:00" in api.last_text(OWNER)


# ---------- start-up ----------


async def build(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_NAME", str(tmp_path / "start.db"))
    builder = Application.builder().request(FakeTelegram()).get_updates_request(FakeTelegram()).updater(None)
    return build_application(token="1:TEST", builder=builder)


async def test_env_value_is_the_starting_zone_only(tmp_path, monkeypatch):
    monkeypatch.setenv("SALON_TIMEZONE", "Asia/Yerevan")
    await build(tmp_path, monkeypatch)
    assert tu.zone_name() == "Asia/Yerevan" and db.get_setting("timezone") == "Asia/Yerevan"

    settings.apply_timezone("Asia/Dubai")  # the owner changes it in Settings
    await build(tmp_path, monkeypatch)  # restart
    assert tu.zone_name() == "Asia/Dubai"


async def test_bad_env_value_falls_back_to_the_server_clock(tmp_path, monkeypatch):
    monkeypatch.setenv("SALON_TIMEZONE", "Mars/Olympus")
    await build(tmp_path, monkeypatch)
    assert tu.zone_name() is None and db.get_setting("timezone") is None


async def test_old_database_times_are_converted_once(tmp_path, monkeypatch, server_in_los_angeles):
    path = str(tmp_path / "start.db")
    conn = sqlite3.connect(path)
    conn.execute("""
        CREATE TABLE appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT, client_name TEXT NOT NULL,
            client_contact TEXT, service TEXT, appointment_time TEXT NOT NULL,
            status TEXT DEFAULT 'pending', reminder_sent INTEGER DEFAULT 0, created_at TEXT)
    """)
    conn.execute(
        "INSERT INTO appointments (client_name, service, appointment_time) "
        "VALUES ('Old', 'Haircut', '2030-01-01T10:00:00')"
    )
    conn.commit()
    conn.close()

    monkeypatch.setenv("SALON_TIMEZONE", "Asia/Yerevan")
    await build(tmp_path, monkeypatch)
    assert stored_time() == "2030-01-01T06:00:00+00:00"  # 10:00 was the salon's clock
    await build(tmp_path, monkeypatch)
    assert stored_time() == "2030-01-01T06:00:00+00:00"  # not shifted a second time


async def test_old_database_without_a_zone_uses_the_server_clock(
    tmp_path, monkeypatch, server_in_los_angeles
):
    path = str(tmp_path / "start.db")
    conn = sqlite3.connect(path)
    conn.execute("""
        CREATE TABLE appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT, client_name TEXT NOT NULL,
            client_contact TEXT, service TEXT, appointment_time TEXT NOT NULL,
            status TEXT DEFAULT 'pending', reminder_sent INTEGER DEFAULT 0, created_at TEXT)
    """)
    conn.execute(
        "INSERT INTO appointments (client_name, service, appointment_time) "
        "VALUES ('Old', 'Haircut', '2030-01-01T10:00:00')"
    )
    conn.commit()
    conn.close()
    monkeypatch.delenv("SALON_TIMEZONE", raising=False)
    await build(tmp_path, monkeypatch)
    assert stored_time() == "2030-01-01T18:00:00+00:00"  # 10:00 Pacific, as the old code meant it


# ---------- helpers ----------


def test_offset_label_handles_half_hours_and_west():
    tu.set_zone("Asia/Kolkata")
    assert tu.offset_label(datetime(2026, 12, 1, tzinfo=UTC)) == "UTC+05:30"
    tu.set_zone("America/New_York")
    assert tu.offset_label(datetime(2026, 12, 1, tzinfo=UTC)) == "UTC-05:00"
    tu.set_zone(None)


def test_find_zones():
    assert tu.find_zones("Asia/Yerevan") == ["Asia/Yerevan"]
    assert tu.find_zones("  new york ") == ["America/New_York"]
    assert tu.find_zones("") == [] and tu.find_zones("zzzz") == []
    assert len(tu.find_zones("a")) <= 8

import sqlite3
from datetime import datetime, timedelta

from salon_bot import timeutil as tu

DB_NAME = "appointments.db"
SCHEMA_VERSION = 2


def init_db():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_name TEXT NOT NULL,
            client_contact TEXT,
            service TEXT,
            appointment_time TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            reminder_sent INTEGER DEFAULT 0,
            created_at TEXT,
            invite_token TEXT
        )
    """)
    # Databases created before invite links existed don't have the column yet.
    columns = [row[1] for row in c.execute("PRAGMA table_info(appointments)")]
    if "invite_token" not in columns:
        c.execute("ALTER TABLE appointments ADD COLUMN invite_token TEXT")
    c.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_appointments_invite_token
        ON appointments (invite_token) WHERE invite_token IS NOT NULL
    """)
    c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")

    # Schema version 2: appointment times are stored in UTC. Older files hold
    # wall-clock times with no offset; read them in the salon's zone (or the
    # server clock when none is set) and rewrite them once.
    version = c.execute("PRAGMA user_version").fetchone()[0]
    if version < SCHEMA_VERSION:
        for appt_id, stored in c.execute("SELECT id, appointment_time FROM appointments").fetchall():
            if datetime.fromisoformat(stored).tzinfo is None:
                c.execute(
                    "UPDATE appointments SET appointment_time = ? WHERE id = ?",
                    (tu.to_storage(datetime.fromisoformat(stored)), appt_id),
                )
        c.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
    conn.close()


def get_setting(key, default=None):
    conn = sqlite3.connect(DB_NAME)
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    conn.close()
    return row[0] if row else default


def set_setting(key, value):
    conn = sqlite3.connect(DB_NAME)
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()
    conn.close()


def add_appointment(client_name, client_contact, service, appointment_time, invite_token=None):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO appointments
        (client_name, client_contact, service, appointment_time, created_at, invite_token)
        VALUES (?, ?, ?, ?, ?, ?)
    """,
        (
            client_name,
            client_contact,
            service,
            tu.to_storage(appointment_time),
            tu.to_storage(tu.now_utc()),
            invite_token,
        ),
    )
    conn.commit()
    appointment_id = c.lastrowid
    conn.close()
    return appointment_id


def get_appointments_for_day(target_date):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    start, end = tu.day_bounds(target_date)  # the salon's calendar day, in UTC
    c.execute(
        """
        SELECT id, client_name, client_contact, service, appointment_time, status
        FROM appointments
        WHERE appointment_time >= ? AND appointment_time < ?
        ORDER BY appointment_time
    """,
        (tu.to_storage(start), tu.to_storage(end)),
    )
    rows = c.fetchall()
    conn.close()
    return rows


def get_upcoming(limit=20):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        """
        SELECT id, client_name, client_contact, service, appointment_time, status
        FROM appointments
        WHERE appointment_time >= ?
        ORDER BY appointment_time
        LIMIT ?
    """,
        (tu.to_storage(tu.now_utc()), limit),
    )
    rows = c.fetchall()
    conn.close()
    return rows


def delete_appointment(appointment_id):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("DELETE FROM appointments WHERE id = ?", (appointment_id,))
    conn.commit()
    conn.close()


def get_appointments_needing_reminder():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    now = tu.now_utc()
    cutoff = now + timedelta(hours=24)
    c.execute(
        """
        SELECT id, client_name, client_contact, service, appointment_time
        FROM appointments
        WHERE reminder_sent = 0
          AND status != 'cancelled'
          AND client_contact IS NOT NULL
          AND client_contact != '0'
          AND appointment_time >= ? AND appointment_time <= ?
        ORDER BY appointment_time
    """,
        (tu.to_storage(now), tu.to_storage(cutoff)),
    )
    rows = c.fetchall()
    conn.close()
    return rows


def get_appointment(appointment_id):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        """
        SELECT id, client_name, client_contact, service, appointment_time, status
        FROM appointments WHERE id = ?
    """,
        (appointment_id,),
    )
    row = c.fetchone()
    conn.close()
    return row


def mark_reminder_sent(appointment_id):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("UPDATE appointments SET reminder_sent = 1 WHERE id = ?", (appointment_id,))
    conn.commit()
    conn.close()


def update_status(appointment_id, status):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("UPDATE appointments SET status = ? WHERE id = ?", (status, appointment_id))
    conn.commit()
    conn.close()


def update_appointment_time(appointment_id, appointment_time):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        "UPDATE appointments SET appointment_time = ?, reminder_sent = 0 WHERE id = ?",
        (tu.to_storage(appointment_time), appointment_id),
    )
    conn.commit()
    conn.close()


def move_upcoming_to_current_zone(wall_clock_times):
    """After a zone change: keep each appointment at the same clock time in the new zone.

    wall_clock_times is a list of (appointment_id, naive datetime) taken before the change.
    Reminder flags are left as they are.
    """
    conn = sqlite3.connect(DB_NAME)
    conn.executemany(
        "UPDATE appointments SET appointment_time = ? WHERE id = ?",
        [(tu.to_storage(naive), appt_id) for appt_id, naive in wall_clock_times],
    )
    conn.commit()
    conn.close()


# ---------- invite links ----------


def get_invite_token(appointment_id):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("SELECT invite_token FROM appointments WHERE id = ?", (appointment_id,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def set_invite_token(appointment_id, invite_token):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("UPDATE appointments SET invite_token = ? WHERE id = ?", (invite_token, appointment_id))
    conn.commit()
    conn.close()


def get_appointment_by_token(invite_token):
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        """
        SELECT id, client_name, client_contact, service, appointment_time, status
        FROM appointments WHERE invite_token = ?
    """,
        (invite_token,),
    )
    row = c.fetchone()
    conn.close()
    return row


def link_client(appointment_id, telegram_id):
    """Attach a Telegram user to an appointment so reminders can reach them."""
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        "UPDATE appointments SET client_contact = ?, reminder_sent = 0 WHERE id = ?",
        (str(telegram_id), appointment_id),
    )
    conn.commit()
    conn.close()


def unlink_client(appointment_id, new_invite_token):
    """Drop the linked client and replace the link, so the old one stops working."""
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        "UPDATE appointments SET client_contact = NULL, invite_token = ?, reminder_sent = 0 WHERE id = ?",
        (new_invite_token, appointment_id),
    )
    conn.commit()
    conn.close()


def find_linked_contact(client_name):
    """Telegram ID from the most recent appointment where a client with this name was linked."""
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        """
        SELECT client_contact FROM appointments
        WHERE lower(client_name) = lower(?)
          AND client_contact IS NOT NULL AND client_contact != '0'
        ORDER BY id DESC LIMIT 1
    """,
        (client_name,),
    )
    row = c.fetchone()
    conn.close()
    return row[0] if row else None


def get_unlinked_due():
    """Appointments in the next 24h that have an invite link nobody has opened yet."""
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    now = tu.now_utc()
    cutoff = now + timedelta(hours=24)
    c.execute(
        """
        SELECT id, client_name, service, appointment_time
        FROM appointments
        WHERE reminder_sent = 0
          AND status != 'cancelled'
          AND client_contact IS NULL
          AND invite_token IS NOT NULL
          AND appointment_time >= ? AND appointment_time <= ?
        ORDER BY appointment_time
    """,
        (tu.to_storage(now), tu.to_storage(cutoff)),
    )
    rows = c.fetchall()
    conn.close()
    return rows

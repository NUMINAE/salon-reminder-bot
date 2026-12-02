# Salon Reminder Bot

A Telegram bot that takes appointment scheduling and reminders off a salon
owner's plate. The owner books appointments through a guided, button-driven
flow instead of a paper diary or a spreadsheet; the bot then automatically
messages each client 24 hours ahead with a one-tap Confirm/Cancel prompt.

## The problem it solves

Small salons lose money to no-shows and lose time to the same few DMs
over and over — "what time is my appointment again?", "can I confirm?",
"I need to cancel." This bot automates that conversation:

- Every appointment gets an automatic reminder 24 hours before it starts.
- Clients confirm or cancel with a single tap, no typing required.
- The owner is notified immediately of every confirmation, cancellation,
  or undo, and is told explicitly when a reminder couldn't be delivered
  (e.g. the client never started the bot).
- The owner manages the whole schedule — adding, rescheduling, editing,
  deleting — through inline buttons, without memorizing commands.

## Features

**Owner navigation**
- Inline main menu (Add appointment / Today / Tomorrow / Upcoming / Settings),
  reachable via `/start` or any "« Back to menu" button.
- A persistent reply keyboard (Add / Today / Tomorrow / Upcoming / Settings)
  pinned below the chat, for one-tap access without opening a menu — owner
  only, clients never see it.
- All owner commands are registered in Telegram's native `/` command list.

**Adding an appointment (`/add`)**
- Client name (typed).
- Service — inline picker (Haircut, Colouring, Manicure, Pedicure, Styling,
  Treatment) or "Other…" to type a custom service.
- Date — quick-pick row for the next 7 days ("Today", "Tomorrow", "Sat 22"…)
  or "Type a date instead" for anything further out.
- Time — a 09:00–20:00 grid in 30-minute steps, or "Type a time instead"
  for anything off-grid.
- Reminders — pick how the client gets them:
  - **Invite link (recommended).** The bot makes a personal link and a QR
    code for this appointment. Send it with the "Send to client" button or
    forward the QR message. The client opens it, presses Start once, and is
    linked. Nobody has to look up an ID.
  - **Use a returning client's Telegram.** Offered when a client with the
    same name was linked before.
  - **Enter Telegram ID.** The manual fallback.
  - **Save without reminders.**
- A summary card on save, with "Add another" / "Done" buttons.

**Invite links**
- Each link works for one appointment and one Telegram account. A second
  account that opens it is refused.
- The owner is told when the client opens the link.
- "Invite link" on any appointment card shows the link and QR code again.
  "Unlink and make a new link" detaches the client and retires the old link.
- If the appointment is less than 24 hours away and the link is still
  unopened, the owner gets one warning with a shortcut to the link. A client
  who links late still gets the reminder.

**Viewing the schedule**
- `/today` and `/tomorrow` — a single, column-aligned message per day.
- `/list` (Upcoming) — a single compact table (ID, date, time, client,
  service, status) with a "🔧 Manage appointments" button that opens a
  numbered selector for Edit/Delete on any appointment.
- Edit lets you reschedule (same date/time picker as `/add`), or mark an
  appointment confirmed/cancelled directly.
- Delete asks for confirmation before removing anything.

**Time zones**
- The salon has its own time zone, set in Settings with buttons for common
  zones or by typing any city ("Yerevan", "Lisbon") or zone name
  ("Asia/Almaty").
- Times are typed and shown in the salon's zone and stored in UTC, so
  reminders go out at the right moment wherever the bot is hosted.
  Daylight saving changes are handled by the zone rules.
- The home screen and Settings show the current salon time, so a wrong
  zone is easy to spot.
- Changing the zone keeps every upcoming appointment at the same clock
  time.

**Automated reminders**
- A background job checks every 5 minutes for appointments starting within
  24 hours that haven't been reminded yet, aren't cancelled, and have a
  real client contact.
- The client gets a message with Confirm / Cancel buttons.
  - **Confirm** is a single tap, then the message shows "Confirmed" with
    an Undo button (active for 5 minutes).
  - **Cancel** opens a "Cancel this appointment?" step first — the status
    only changes, and the owner is only notified, after "Yes, cancel".
  - **Undo** is also available after a completed cancellation, for the
    same short window, and notifies the owner that the cancellation was
    reversed.
- If a reminder can't be delivered (the client hasn't started the bot),
  it's logged and the owner is notified instead of the job failing silently.

## Screenshots

_TODO: add screenshots of the main menu, the /add flow, the Upcoming list,
and a client-side reminder prompt here._

## Setup

### 1. Clone and enter the project

```bash
git clone <your-repo-url>
cd salon-reminder-bot
```

### 2. Create a virtual environment and install dependencies

```bash
python -m venv venv

# Windows
venv\Scripts\activate

# macOS/Linux
source venv/bin/activate

pip install -r requirements.txt
```

### 3. Get a bot token from BotFather

1. Open Telegram and start a chat with [@BotFather](https://t.me/BotFather).
2. Send `/newbot` and follow the prompts (choose a name and a unique
   username ending in `bot`).
3. BotFather replies with an API token that looks like
   `123456789:AAExampleTokenxxxxxxxxxxxxxxxxxxxxx`. Copy it.

### 4. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env` and fill in:

- `BOT_TOKEN` — the token from BotFather.
- `OWNER_ID` — your own numeric Telegram ID (see below).
- `SALON_TIMEZONE` — your salon's time zone as an IANA name, for example
  `Asia/Yerevan`. It is the starting value only: once the bot runs you
  change it in Settings, and that choice wins. If you leave it out, the
  bot follows the server clock and asks you to set a zone.

### 5. Find your Telegram ID (owner)

1. Open a chat with your bot (search for its username, or use the link
   BotFather gave you).
2. Send `/start`.
3. The bot replies with your Telegram ID. Put it in `OWNER_ID` in `.env`.

Clients do not need their ID. They open the invite link the bot makes for
their appointment and press Start. The manual ID is still accepted as a
fallback: a client who sends `/start` without a link sees their ID.

### 6. Run the bot

```bash
python bot.py
```

You should see `Bot is running. Press Ctrl+C to stop.` in the terminal.
Message the bot from the `OWNER_ID` account to see the main menu. If
`.env` is missing a value, the bot stops at once and names it.

### 7. Run the tests and checks (optional)

```bash
pip install -r requirements-dev.txt
pytest            # 77 tests
ruff check .      # lint
ruff format --check .
mypy              # types
```

The tests run the real handlers against an in-memory stand-in for the
Telegram API. They need no token and send nothing to Telegram. GitHub
Actions runs all of this on every push, on Ubuntu and Windows with Python
3.12 and 3.14, walks through the Mini App demo in a browser, and audits
the dependencies for known vulnerabilities every week.

## Project layout

```
bot.py                      start the bot: python bot.py
salon_bot/
  app.py                    builds the bot: every handler and the reminder job
  config.py                 reads .env, sets up logging
  database.py               SQLite storage, times kept in UTC
  timeutil.py               the salon time zone
  invites.py                invite links and QR codes
  ui.py                     texts, keyboards, constants
  handlers/
    home.py                 menu, day lists, /start and invite links
    booking.py              /add and rescheduling
    appointments.py         one appointment's card: edit, delete, invite link
    reminders.py            the reminder job and the client's buttons
    settings.py             the time zone setting
docs/                       the Mini App demo (GitHub Pages)
tests/                      bot tests
scripts/check_miniapp.py    browser walk-through of the Mini App demo
```

## Known limitations

- **Upgrading an older database.** Appointment times saved before time
  zones existed had no zone attached. On the first start after upgrading
  they are read as salon time (`SALON_TIMEZONE`, or the server clock if
  that is not set) and converted once. Set `SALON_TIMEZONE` before that
  first start.
- **Clients must start the bot before they can receive messages.** Telegram
  only allows a bot to message a user after that user has opened a chat
  with it. The invite link takes care of this: opening it and pressing
  Start is the one step. A client added by manual ID who never started the
  bot can't be reached — the bot detects this, skips the send, and
  notifies the owner.
- **Single-salon, single-owner.** There's one `OWNER_ID` with full access
  to every appointment in one shared database. There's no multi-tenant
  support, no per-staff logins, and no concept of multiple salons or
  calendars in the same deployment.

## Licence

MIT. See [LICENSE](LICENSE).

---
**Developed by Numinae Studio**  
* **X:** [@numinae](https://x.com/numinae)  
* **Instagram:** [@numinae.studio](https://instagram.com/numinae.studio)
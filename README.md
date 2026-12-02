# Salon Reminder Bot

[![CI](https://github.com/NUMINAE/salon-reminder-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/NUMINAE/salon-reminder-bot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.12 and 3.14](https://img.shields.io/badge/python-3.12_and_3.14-blue.svg)](pyproject.toml)
[![Mini App demo](https://img.shields.io/badge/Mini_App-open_in_Telegram-5E8C6A.svg)](https://t.me/Salonreminder_bot?startapp)

A Telegram bot that cuts no-shows for small salons. The owner books
appointments with buttons, the client links their Telegram once through a
personal invite link, and the bot reminds them the day before with
Confirm and Cancel buttons. A Telegram Mini App lets clients book, move
and cancel on their own, and gives the owner a view of the day.

**Try the demo:**
[in Telegram](https://t.me/Salonreminder_bot?startapp) ·
[owner's view in Telegram](https://t.me/Salonreminder_bot?startapp=owner) ·
[in the browser](https://numinae.github.io/salon-reminder-bot/)

It runs on sample data. In Telegram it opens from the **Open demo** button
in [@Salonreminder_bot](https://t.me/Salonreminder_bot) and follows your
light or dark theme.

![The Mini App, a reminder in the chat, and the owner's day](media/salon-hero.png)

## The problem it solves

Small salons lose money to no-shows and time to the same messages over and
over: "what time is my appointment?", "can I confirm?", "I need to cancel."

- Every appointment gets a reminder 24 hours before, on the salon's own clock.
- Clients confirm or cancel with one tap.
- The owner is told at once about every confirmation, cancellation and
  undo, and when a reminder could not be delivered.
- Nobody has to find a numeric Telegram ID: the client opens one link.

## How the invite link works

![Owner books, sends the link, client presses Start, owner is told](media/salon-invite-link.png)

1. The owner adds the appointment (`/add`: name, service, date, time) and
   picks **Invite link** at the last step.
2. The bot makes a personal link and a QR code. **Send to client** opens
   Telegram's share list with the message ready; the QR message can be
   forwarded too.
3. The client opens the link and presses **Start**. Their Telegram is now
   linked to that appointment, and the reminder comes the day before.
4. The owner gets a note when the link is opened, and again when the client
   confirms or cancels.

Each link works for one appointment and one Telegram account; a second
account that opens it is refused. A returning client can be reused without
a new link, and the manual Telegram ID still works as a fallback. If an
appointment is less than 24 hours away and its link is still unopened, the
owner gets one warning with a shortcut to resend it.

## The Mini App

A static demo on GitHub Pages ([`docs/`](docs)), opened from the bot's
**Open demo** menu button or a `t.me/Salonreminder_bot?startapp` link
(`startapp=owner` opens the owner's view). It follows the user's Telegram
light or dark theme and uses Telegram's back button. Bookings made in the demo stay in that
browser only; nothing is sent to a salon.

**For clients:** services with prices and durations, free times for the
next two weeks (taken and past times can't be picked, Sundays are closed,
and it opens on the first day that still has a free time),
a confirmation screen, and **My appointments** with Move and Cancel.

![Client screens: services, times, booked, my appointments](media/salon-miniapp-client.png)

**For the owner:** the day as a timeline with a line for the current time,
counts of confirmed, waiting and cancelled bookings, other days one tap
away, and a sheet to confirm, cancel or restore a booking or add a new one.

![Owner screens: day view, booking sheet, light theme](media/salon-miniapp-owner.png)

## Owner tools in the chat

![Menu, appointment card, time zone setting](media/salon-owner-tools.png)

- **Menu and pinned keyboard:** Add, Today, Tomorrow, Upcoming and Settings
  are always one tap away (owner only; clients never see them). All
  commands are also in Telegram's `/` list.
- **Adding:** service, date and time pickers, with "type it instead" for
  anything off the grid.
- **Lists:** `/today`, `/tomorrow` and `/list` (Upcoming) as compact tables.
  **Manage appointments** opens any appointment's card.
- **Appointment card:** reminder status, Edit (reschedule, mark confirmed or
  cancelled), Delete (asks first), and Invite link (show it again, or unlink
  the client and make a new link).
- **Time zone:** set in Settings with buttons for common zones or by typing
  any city. Times are typed and shown in salon time and stored in UTC, so
  reminders go out at the right moment wherever the bot is hosted.
  Daylight saving is handled. Changing the zone keeps upcoming appointments
  at the same clock time.

## Reminders

A job checks every 5 minutes for appointments starting within 24 hours
that have a linked client and haven't been reminded yet.

- **Confirm** is one tap; the message then shows an **Undo** button for 5
  minutes.
- **Cancel** asks "Cancel this appointment?" first. Undo works here too.
- The buttons only work for the client the reminder was sent to.
- If Telegram refuses the message (the client never started the bot), the
  owner is told instead.

## Setup

### 1. Clone and enter the project

```bash
git clone https://github.com/NUMINAE/salon-reminder-bot.git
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
- **The Mini App is a demo.** It runs on sample data in the browser and is
  not connected to the bot's database. Connecting it means hosting a small
  API next to the bot, which this project does not include.
- **Single-salon, single-owner.** There's one `OWNER_ID` with full access
  to every appointment in one shared database. There's no multi-tenant
  support, no per-staff logins, and no concept of multiple salons or
  calendars in the same deployment.

## Licence

[MIT](LICENSE) © 2026 NUMINAE

---

Built by Numinae: Telegram bots, Mini Apps and websites.
More work at [numinae.github.io](https://numinae.github.io) · Telegram [@NuminaeStudio](https://t.me/NuminaeStudio)

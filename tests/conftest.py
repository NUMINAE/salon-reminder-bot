"""Offline test harness.

The real Application and every real handler run here. Only the network layer is
replaced: FakeTelegram answers Bot API calls in memory and records them, so no
token is needed and nothing is ever sent to Telegram.
"""

import itertools
import json
import os

import pytest
import pytest_asyncio
from telegram import Update
from telegram.ext import Application
from telegram.request import BaseRequest

os.environ.setdefault("BOT_TOKEN", "1:TEST")
os.environ.setdefault("OWNER_ID", "1000")
from salon_bot import config  # noqa: E402
from salon_bot import database as db  # noqa: E402
from salon_bot import timeutil as tu  # noqa: E402
from salon_bot.app import build_application  # noqa: E402

OWNER = 1000
BOT_USERNAME = "SalonTestBot"


class FakeTelegram(BaseRequest):
    """Stands in for api.telegram.org. Keeps every call in self.calls."""

    def __init__(self):
        self.calls = []
        self._message_ids = itertools.count(500)
        self.unreachable = set()  # chat ids that have "never started the bot"

    @property
    def read_timeout(self):
        return 1.0

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    async def do_request(self, url, method, request_data=None, *args, **kwargs):
        api_method = url.rsplit("/", 1)[-1]
        params = dict(request_data.parameters) if request_data else {}
        self.calls.append((api_method, params))

        if api_method == "getMe":
            result = {"id": 42, "is_bot": True, "first_name": "Salon", "username": BOT_USERNAME}
        elif api_method in ("sendMessage", "sendPhoto", "editMessageText", "editMessageReplyMarkup"):
            chat_id = int(params.get("chat_id", 0))
            if api_method.startswith("send") and chat_id in self.unreachable:
                body = {
                    "ok": False,
                    "error_code": 403,
                    "description": "Forbidden: bot can't initiate conversation with a user",
                }
                return 403, json.dumps(body).encode()
            result = {
                "message_id": int(params.get("message_id") or next(self._message_ids)),
                "date": 1_800_000_000,
                "chat": {"id": chat_id, "type": "private"},
                "text": params.get("text", ""),
            }
        else:  # answerCallbackQuery, setMyCommands, ...
            result = True
        return 200, json.dumps({"ok": True, "result": result}).encode()

    # ----- helpers for assertions -----

    def sent(self, method=None, chat_id=None):
        out = []
        for name, params in self.calls:
            if method and name != method:
                continue
            if chat_id is not None and int(params.get("chat_id", 0)) != chat_id:
                continue
            out.append(params)
        return out

    def last_text(self, chat_id):
        for name, params in reversed(self.calls):
            if name in ("sendMessage", "editMessageText") and int(params.get("chat_id", 0)) == chat_id:
                return params["text"]
        return None

    def last_buttons(self, chat_id):
        """Flat list of inline buttons on the most recent message that had any."""
        for _name, params in reversed(self.calls):
            if int(params.get("chat_id", 0)) != chat_id or "reply_markup" not in params:
                continue
            markup = params["reply_markup"]
            if isinstance(markup, str):
                markup = json.loads(markup)
            if "inline_keyboard" in markup:
                return [b for row in markup["inline_keyboard"] for b in row]
        return []

    def clear(self):
        self.calls.clear()


class Chat:
    """Feeds updates from one Telegram user into the Application."""

    _update_ids = itertools.count(1)

    def __init__(self, app, api, user_id, first_name="User"):
        self.app, self.api, self.user_id, self.first_name = app, api, user_id, first_name

    def _user(self):
        return {"id": self.user_id, "is_bot": False, "first_name": self.first_name}

    async def send(self, text):
        message = {
            "message_id": next(self.api._message_ids),
            "date": 1_800_000_000,
            "chat": {"id": self.user_id, "type": "private"},
            "from": self._user(),
            "text": text,
        }
        if text.startswith("/"):
            message["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
        await self._process({"message": message})

    async def tap(self, data, message_id=777):
        await self._process(
            {
                "callback_query": {
                    "id": str(next(self._update_ids)),
                    "from": self._user(),
                    "chat_instance": "x",
                    "data": data,
                    "message": {
                        "message_id": message_id,
                        "date": 1_800_000_000,
                        "chat": {"id": self.user_id, "type": "private"},
                        "from": {"id": 42, "is_bot": True, "first_name": "Salon"},
                        "text": "previous",
                    },
                }
            }
        )

    async def tap_label(self, label_part):
        """Tap the button on the latest keyboard whose label contains label_part."""
        for button in self.api.last_buttons(self.user_id):
            if label_part in button["text"] and "callback_data" in button:
                return await self.tap(button["callback_data"])
        raise AssertionError(
            f"No button containing {label_part!r} in "
            f"{[b['text'] for b in self.api.last_buttons(self.user_id)]}"
        )

    async def _process(self, payload):
        payload["update_id"] = next(self._update_ids)
        await self.app.process_update(Update.de_json(payload, self.app.bot))


@pytest.fixture(autouse=True)
def reset_time_zone():
    tu.set_zone(None)
    yield
    tu.set_zone(None)


@pytest.fixture
def api():
    return FakeTelegram()


@pytest_asyncio.fixture
async def app(tmp_path, monkeypatch, api):
    monkeypatch.setattr(db, "DB_NAME", str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "OWNER_ID", OWNER)
    monkeypatch.delenv("SALON_TIMEZONE", raising=False)
    builder = Application.builder().request(api).get_updates_request(FakeTelegram()).updater(None)
    application = build_application(token="1:TEST", builder=builder)
    await application.initialize()
    api.clear()
    yield application
    await application.shutdown()
    tu.set_zone(None)


@pytest.fixture
def owner(app, api):
    return Chat(app, api, OWNER, "Owner")


@pytest.fixture
def client(app, api):
    return Chat(app, api, 2000, "Anna")

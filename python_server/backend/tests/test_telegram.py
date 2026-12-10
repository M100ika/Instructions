"""Telegram: one-time linking via the poller and delivery through the outbox."""

import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from app import calls, main, outbox
from app.db import SessionLocal
from app.errors import IntegrationError
from app.models import IntegrationAttempt, IntegrationCommand, TaskEvent, TelegramLink, TelegramLinkCode, now
from app.telegram import Poller, TelegramClient, TelegramSettings

TOKEN = "123456:" + "T" * 30


def telegram_config(**kwargs):
    return TelegramSettings(enabled=True, bot_token=TOKEN, bot_username="ets_test_bot", **kwargs)


class Bot:
    """Bot API double: getUpdates from a list, sendMessage recorded or failing on demand."""

    def __init__(self):
        self.updates = []
        self.sent = []
        self.fail = None

    def handler(self, request):
        method = request.url.path.rsplit("/", 1)[1]
        body = json.loads(request.content)
        if method == "getUpdates":
            result = [u for u in self.updates if u["update_id"] >= body["offset"]]
            return httpx.Response(200, json={"ok": True, "result": result})
        if self.fail is not None:
            if isinstance(self.fail, Exception):
                raise self.fail
            return self.fail
        self.sent.append(body)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": len(self.sent)}})

    def factory(self, config):
        return TelegramClient(config, transport=httpx.MockTransport(self.handler))

    def message(self, chat_id, text, kind="private"):
        self.updates.append(
            {
                "update_id": 100 + len(self.updates),
                "message": {"chat": {"id": chat_id, "type": kind}, "text": text},
            }
        )

    def replies(self, chat_id):
        return [m["text"] for m in self.sent if m["chat_id"] == chat_id]


@pytest.fixture
def bot(monkeypatch):
    cfg = telegram_config()
    monkeypatch.setattr(main, "TelegramSettings", lambda: cfg)
    monkeypatch.setattr(outbox, "TelegramSettings", lambda: cfg)
    monkeypatch.setattr(calls, "TelegramSettings", lambda: cfg)
    double = Bot()
    double.config = cfg
    double.poller = Poller(double.factory(cfg))
    return double


def linked_chat(user_id):
    with SessionLocal() as db:
        link = db.get(TelegramLink, user_id)
        return link.chat_id if link else None


def test_one_time_code_links_private_chat_once(login, seed, bot):
    engineer = login("engineer_a")
    assert engineer.get("/api/telegram").json()["linked"] is False
    issued = engineer.post("/api/telegram/code").json()
    code = issued["code"]
    assert len(code) == 10 and issued["deep_link"] == f"https://t.me/ets_test_bot?start={code}"
    with SessionLocal() as db:
        assert db.scalar(select(TelegramLinkCode.code_hash)) not in {code, code.lower()}

    bot.message(555, f"/start {code.lower()}")
    bot.poller.poll_once()
    assert linked_chat(seed["engineer_a"]) == 555
    assert "подключены" in bot.replies(555)[0]
    assert engineer.get("/api/telegram").json()["linked"] is True
    bot.poller.poll_once()
    assert len(bot.sent) == 1, "an applied update must not be processed twice"

    bot.message(777, f"/start {code}")
    bot.message(888, f"/start {code}", kind="group")
    bot.poller.poll_once()
    assert "недействителен" in bot.replies(777)[0] and bot.replies(888) == []
    assert linked_chat(seed["engineer_a"]) == 555

    bot.message(555, "/stop")
    bot.poller.poll_once()
    assert linked_chat(seed["engineer_a"]) is None and "отключены" in bot.replies(555)[-1]


def test_expired_code_fails_and_relinking_moves_the_chat(login, seed, bot):
    a, b = login("engineer_a"), login("engineer_b")
    code = a.post("/api/telegram/code").json()["code"]
    with SessionLocal() as db:
        db.scalar(select(TelegramLinkCode)).expires_at = now() - timedelta(seconds=1)
        db.commit()
    bot.message(555, f"/start {code}")
    bot.poller.poll_once()
    assert linked_chat(seed["engineer_a"]) is None
    for client in (a, b):
        bot.message(555, "/start " + client.post("/api/telegram/code").json()["code"])
    bot.poller.poll_once()
    # One chat belongs to one employee: the second code moved it.
    assert linked_chat(seed["engineer_a"]) is None and linked_chat(seed["engineer_b"]) == 555


def test_code_guessing_is_throttled_per_chat(login, seed, bot):
    for attempt in range(5):
        bot.message(555, f"/start WRONG{attempt}")
    bot.message(555, "/start " + login("engineer_a").post("/api/telegram/code").json()["code"])
    bot.poller.poll_once()
    assert linked_chat(seed["engineer_a"]) is None
    assert len(bot.replies(555)) == 5


def task_with_assignee(login, seed):
    senior = login("senior_a")
    task = senior.post(
        "/api/tasks",
        json={
            "title": "Проверить щит",
            "description": "Секретное описание",
            "direction_id": seed["a"],
            "responsible_senior_id": seed["senior_a"],
        },
    ).json()
    senior.post(f"/api/tasks/{task['id']}/assign", json={"version": 1, "assignee_id": seed["engineer_a"]})
    with SessionLocal() as db:
        db.add(TelegramLink(user_id=seed["engineer_a"], chat_id=555))
        db.commit()
    return senior, task["id"]


def deliver(bot):
    outbox.process_outbox(budget=30, telegram=(bot.config, bot.factory))


def test_notify_rules_and_server_built_message(login, seed, bot, monkeypatch):
    senior, task_id = task_with_assignee(login, seed)
    path = f"/api/tasks/{task_id}/notify"
    assert login("senior_b").post(path, json={"recipient_id": seed["engineer_a"]}).status_code == 403
    assert login("engineer_a").post(path, json={"recipient_id": seed["engineer_a"]}).status_code == 403
    assert senior.post(path, json={"recipient_id": seed["engineer_b"]}).status_code == 422
    unlinked = senior.post(path, json={"recipient_id": seed["senior_a"]})
    assert unlinked.status_code == 409 and "не подключил" in unlinked.json()["detail"]
    assert senior.post(path, json={"recipient_id": seed["engineer_a"], "chat_id": 1}).status_code == 422

    created = senior.post(path, json={"recipient_id": seed["engineer_a"]})
    assert created.status_code == 201, created.text
    assert senior.post(path, json={"recipient_id": seed["engineer_a"]}).status_code == 409
    with SessionLocal() as db:
        text = db.get(IntegrationCommand, created.json()["id"]).payload["text"]
    assert f"задача № {task_id}" in text and "Проверить щит" in text
    assert f"/?task={task_id}" in text and "Секретное" not in text

    deliver(bot)
    assert bot.sent == [{"chat_id": 555, "text": text, "link_preview_options": {"is_disabled": True}}]
    card = senior.get(f"/api/tasks/{task_id}").json()
    assert card["telegram"]["messages"][0]["status"] == "succeeded"
    assert {r["id"]: r["linked"] for r in card["telegram"]["recipients"]} == {
        seed["engineer_a"]: True,
        seed["senior_a"]: False,
    }
    assert "telegram_delivered" in [e["action"] for e in card["events"]]
    assert login("engineer_a").get(f"/api/tasks/{task_id}").json()["telegram"]["recipients"] is None

    monkeypatch.setattr(main, "TelegramSettings", lambda: TelegramSettings())
    disabled = senior.post(path, json={"recipient_id": seed["engineer_a"]})
    assert disabled.status_code == 409 and "выключен" in disabled.json()["detail"]


def rejected(status, **body):
    return httpx.Response(status, json={"ok": False, "error_code": status, "description": TOKEN, **body})


@pytest.mark.parametrize(
    "failure, status, needle",
    [
        (httpx.ConnectError("refused"), "pending", "не отправлено"),
        (httpx.ReadTimeout("timeout"), "unknown", "неизвестна"),
        (httpx.Response(502, text=TOKEN), "unknown", "неизвестна"),
        (rejected(429, parameters={"retry_after": 120}), "pending", "подождать"),
        (rejected(403), "failed", "заблокировал"),
        (rejected(400), "failed", "код 400"),
    ],
)
def test_delivery_outcomes_are_classified(login, seed, bot, failure, status, needle):
    senior, task_id = task_with_assignee(login, seed)
    command_id = senior.post(
        f"/api/tasks/{task_id}/notify", json={"recipient_id": seed["engineer_a"]}
    ).json()["id"]
    bot.fail = failure
    deliver(bot)
    with SessionLocal() as db:
        command = db.get(IntegrationCommand, command_id)
        assert command.status == status and needle in command.last_error
        assert TOKEN not in command.last_error and "123456" not in command.last_error
        if needle == "подождать":
            assert command.next_attempt_at > now() + timedelta(seconds=110)
        if status == "unknown":
            assert db.scalar(select(TaskEvent).where(TaskEvent.action == "external_command_unknown"))
    # 'unknown' is never repeated automatically: that could duplicate the message.
    deliver(bot)
    with SessionLocal() as db:
        attempts = db.scalars(select(IntegrationAttempt).where(IntegrationAttempt.command_id == command_id))
        assert len(attempts.all()) == 1


def test_unknown_delivery_is_resent_only_by_decision(login, seed, bot):
    senior, task_id = task_with_assignee(login, seed)
    command_id = senior.post(
        f"/api/tasks/{task_id}/notify", json={"recipient_id": seed["engineer_a"]}
    ).json()["id"]
    bot.fail = httpx.ReadTimeout("timeout")
    deliver(bot)
    bot.fail = None
    retried = senior.post(f"/api/integration-commands/{command_id}/retry")
    assert retried.status_code == 200 and retried.json()["status"] == "pending"
    deliver(bot)
    detail = senior.get(f"/api/integration-commands/{command_id}").json()
    assert detail["status"] == "succeeded"
    assert [row["outcome"] for row in detail["journal"]] == ["unknown", "succeeded"]


def test_recipient_who_unlinked_before_sending_gets_nothing(login, seed, bot):
    senior, task_id = task_with_assignee(login, seed)
    command_id = senior.post(
        f"/api/tasks/{task_id}/notify", json={"recipient_id": seed["engineer_a"]}
    ).json()["id"]
    assert login("engineer_a").post("/api/telegram/unlink").json() == {"linked": False}
    deliver(bot)
    with SessionLocal() as db:
        command = db.get(IntegrationCommand, command_id)
        assert command.status == "failed" and "отключил" in command.last_error
    assert bot.sent == []


@pytest.mark.parametrize(
    "response, needle",
    [(409, "webhook"), (401, "токен")],
)
def test_polling_errors_are_explained(response, needle):
    client = TelegramClient(
        telegram_config(), transport=httpx.MockTransport(lambda _: httpx.Response(response, text=TOKEN))
    )
    with pytest.raises(IntegrationError) as error:
        client.get_updates(0)
    assert needle in str(error.value) and TOKEN not in str(error.value)
    client.close()


def test_status_and_configuration_checks(login, seed, bot):
    assert login("senior_a").get("/api/telegram/status").status_code == 403
    status = login("admin").get("/api/telegram/status").json()
    assert status["ready"] is True and status["linked"] == 0 and status["bot_username"] == "ets_test_bot"
    with pytest.raises(IntegrationError, match="токен"):
        TelegramSettings(enabled=True, bot_token="not-a-token").check()
    with pytest.raises(IntegrationError, match="адрес"):
        telegram_config(api_base="http://127.0.0.1:8081").check()
    telegram_config(api_base="http://127.0.0.1:8081", allow_http=True).check()

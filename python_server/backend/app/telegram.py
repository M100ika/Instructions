"""Telegram bot: long polling for one-time account linking and message delivery for the outbox.

Telegram is an external service: when it is disabled or unreachable the cabinet keeps working.
The browser never supplies a chat_id or message text; both are built from the database.
Run the poller as `python -m app.telegram` (one instance per bot token, enforced by a lock).
"""

import hashlib
import logging
import re
import secrets
import signal
import sys
import time
from datetime import timedelta
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import delete, or_, select, text

from . import service
from .config import settings
from .db import SessionLocal, engine
from .errors import DeliveryUnknown, IntegrationError, TransientError
from .models import (
    AuditEvent,
    IntegrationCommand,
    TelegramLink,
    TelegramLinkCode,
    TelegramState,
    User,
    now,
)

log = logging.getLogger("ets.telegram")
# Unambiguous characters; 10 of 32 symbols = 50 bits, valid for 10 minutes, single use.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 10
CODE_TTL = timedelta(minutes=10)
FAILED_CODES_PER_CHAT = 5
POLLER_LOCK = int.from_bytes(hashlib.sha256(b"ets:telegram-poller").digest()[:8], "big", signed=True)
KINDS = {
    "emergency": "Аварийный ремонт",
    "repair": "Ремонт / диагностика",
    "maintenance": "Плановое ТО",
    "routine": "Рутинная работа",
}
STATUSES = {
    "new": "Новая",
    "assigned": "Назначена",
    "in_progress": "В работе",
    "awaiting_review": "Ожидает контроля",
    "rework": "На доработке",
    "completed": "Выполнена",
    "rejected": "Отклонена",
}
HELP = (
    "Это бот уведомлений ИТС НУ. Чтобы подключить уведомления, получите код в кабинете "
    "(раздел «Профиль») и отправьте его сюда: /start КОД. Отключить: /stop."
)


class TelegramSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="TELEGRAM_", extra="ignore")
    enabled: bool = False
    bot_token: SecretStr = SecretStr("")
    # Optional, only for the https://t.me/<bot>?start=<code> link.
    bot_username: str = Field(default="", pattern=r"^[A-Za-z0-9_]{0,64}$")
    # A local Bot API server may be used; messages still pass through Telegram.
    api_base: str = "https://api.telegram.org"
    allow_http: bool = False
    poll_timeout: int = Field(default=25, ge=0, le=50)

    def check(self):
        if not self.enabled:
            raise IntegrationError("Telegram выключен в настройках сервера")
        parts = urlsplit(self.api_base)
        if (
            (parts.scheme != "https" and not (self.allow_http and parts.scheme == "http"))
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
        ):
            raise IntegrationError("Проверьте адрес Telegram Bot API")
        if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{20,}", self.bot_token.get_secret_value()):
            raise IntegrationError("Не задан корректный токен бота")

    def deep_link(self, code):
        return f"https://t.me/{self.bot_username}?start={code}" if self.bot_username else None


class TelegramClient:
    def __init__(self, config, transport=None):
        config.check()
        self.config = config
        # The token is part of the URL: never log URLs or exception texts of this client.
        self.base = f"{config.api_base.rstrip('/')}/bot{config.bot_token.get_secret_value()}/"
        self.http = httpx.Client(
            timeout=httpx.Timeout(20, connect=10), follow_redirects=False, transport=transport
        )

    def close(self):
        self.http.close()

    @staticmethod
    def payload(response):
        try:
            data = response.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def get_updates(self, offset):
        try:
            response = self.http.post(
                self.base + "getUpdates",
                json={
                    "offset": offset,
                    "timeout": self.config.poll_timeout,
                    "allowed_updates": ["message", "callback_query"],
                },
                timeout=self.config.poll_timeout + 15,
            )
        except httpx.TransportError:
            raise TransientError("Telegram недоступен") from None
        data = self.payload(response)
        if response.status_code == 409:
            raise IntegrationError(
                "У бота настроен webhook или работает другой опрос; long polling недоступен"
            )
        if response.status_code in {401, 404}:
            raise IntegrationError("Telegram не принял токен бота")
        if response.status_code == 429 or response.status_code >= 500:
            retry = (data.get("parameters") or {}).get("retry_after")
            raise TransientError("Telegram временно недоступен", retry if isinstance(retry, int) else None)
        result = data.get("result")
        if not data.get("ok") or not isinstance(result, list):
            raise IntegrationError("Telegram вернул некорректный ответ getUpdates")
        return [item for item in result if isinstance(item, dict) and isinstance(item.get("update_id"), int)]

    def send_message(self, chat_id, message, reply_markup=None):
        body = {"chat_id": chat_id, "text": message, "link_preview_options": {"is_disabled": True}}
        if reply_markup:
            body["reply_markup"] = reply_markup
        try:
            response = self.http.post(self.base + "sendMessage", json=body)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            # The request never reached Telegram.
            raise TransientError("Нет соединения с Telegram; сообщение не отправлено") from None
        except httpx.TransportError:
            raise DeliveryUnknown("Связь с Telegram прервалась после отправки; доставка неизвестна") from None
        data = self.payload(response)
        if response.status_code == 429:
            retry = (data.get("parameters") or {}).get("retry_after")
            raise TransientError("Telegram просит подождать", retry if isinstance(retry, int) else None)
        if response.status_code >= 500 or not data:
            raise DeliveryUnknown("Telegram не подтвердил отправку; доставка неизвестна")
        result = data.get("result")
        if data.get("ok") and isinstance(result, dict) and isinstance(result.get("message_id"), int):
            return result["message_id"]
        code = data.get("error_code") if isinstance(data.get("error_code"), int) else response.status_code
        if code == 403:
            raise IntegrationError("Сотрудник заблокировал бота или удалил чат")
        if code in {401, 404}:
            raise IntegrationError("Telegram не принял токен бота")
        raise IntegrationError(f"Telegram отклонил сообщение (код {code})")

    def answer_callback(self, callback_id, message):
        """Best effort: the button spinner stops and the result is shown to the employee."""
        try:
            self.http.post(
                self.base + "answerCallbackQuery",
                json={"callback_query_id": callback_id, "text": message[:200]},
            )
        except httpx.TransportError:
            log.warning("Telegram callback answer was not delivered")


def hash_code(code):
    return hashlib.sha256(code.encode()).hexdigest()


def new_code(db, user):
    """Replace the user's pending codes; return the plain code once."""
    db.execute(delete(TelegramLinkCode).where(TelegramLinkCode.user_id == user.id))
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    record = TelegramLinkCode(code_hash=hash_code(code), user_id=user.id, expires_at=now() + CODE_TTL)
    db.add(record)
    return code, record.expires_at


def redeem(db, code, chat_id):
    record = db.scalar(
        select(TelegramLinkCode).where(TelegramLinkCode.code_hash == hash_code(code)).with_for_update()
    )
    if record is None:
        return None
    db.delete(record)
    user = db.get(User, record.user_id)
    if record.expires_at < now() or not user or not user.active:
        return None
    # One chat per employee and one employee per chat: re-linking moves the chat.
    db.execute(
        delete(TelegramLink).where(or_(TelegramLink.chat_id == chat_id, TelegramLink.user_id == user.id))
    )
    db.add(TelegramLink(user_id=user.id, chat_id=chat_id))
    db.add(AuditEvent(actor_id=user.id, action="telegram_linked", entity_id=user.id, details={}))
    return user


class Poller:
    def __init__(self, client):
        self.client = client
        self.failures = {}

    def blocked(self, chat_id):
        count, since = self.failures.get(chat_id, (0, time.monotonic()))
        if time.monotonic() - since > CODE_TTL.total_seconds():
            self.failures.pop(chat_id, None)
            return False
        return count >= FAILED_CODES_PER_CHAT

    def failed(self, chat_id):
        count, since = self.failures.get(chat_id, (0, time.monotonic()))
        self.failures[chat_id] = (count + 1, since)

    def callback(self, db, query):
        """A button press. The employee is identified by the linked private chat, not by the data."""
        chat = (query.get("message") or {}).get("chat") or {}
        sender = (query.get("from") or {}).get("id")
        callback_id = str(query.get("id") or "")
        data = str(query.get("data") or "")
        link = db.scalar(select(TelegramLink).where(TelegramLink.chat_id == chat.get("id")))
        if chat.get("type") != "private" or sender != chat.get("id") or link is None:
            return [("answer", callback_id, "Чат не подключён к кабинету")]
        kind, _, value = data.partition(":")
        if kind != "call" or not value.isdigit():
            return [("answer", callback_id, "Неизвестное действие")]
        from . import calls

        user = db.get(User, link.user_id)
        if not user or not user.active:
            return [("answer", callback_id, "Доступ сотрудника отключён")]
        try:
            _, changed = calls.accept(db, user, int(value), via="telegram")
        except HTTPException as exc:
            return [("answer", callback_id, str(exc.detail))]
        return [("answer", callback_id, "Вызов принят" if changed else "Вы уже приняли этот вызов")]

    def handle(self, db, update):
        """Apply one update inside the caller's transaction; return replies to send afterwards."""
        if isinstance(update.get("callback_query"), dict):
            return self.callback(db, update["callback_query"])
        message = update.get("message")
        if not isinstance(message, dict):
            return []
        chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
        chat_id = chat.get("id")
        # Never link group chats: notifications are personal.
        if chat.get("type") != "private" or not isinstance(chat_id, int):
            return []
        command = str(message.get("text") or "").strip()
        if command == "/stop":
            removed = db.execute(delete(TelegramLink).where(TelegramLink.chat_id == chat_id)).rowcount
            return [(chat_id, "Уведомления ИТС НУ отключены." if removed else "Этот чат не был подключён.")]
        if not command.startswith("/start"):
            return [(chat_id, HELP)]
        code = command.removeprefix("/start").strip().upper()
        if not code:
            return [(chat_id, HELP)]
        if self.blocked(chat_id):
            return []
        user = redeem(db, code, chat_id)
        if user is None:
            self.failed(chat_id)
            return [(chat_id, "Код недействителен или устарел. Получите новый код в кабинете.")]
        return [
            (chat_id, f"Уведомления ИТС НУ подключены для сотрудника {user.full_name}. Отключить: /stop.")
        ]

    def poll_once(self):
        with SessionLocal() as db:
            offset = state(db).update_offset
            db.commit()
        for update in self.client.get_updates(offset):
            with SessionLocal() as db:
                current = state(db, lock=True)
                if update["update_id"] < current.update_offset:
                    continue
                replies = self.handle(db, update)
                # The link and the offset are committed together: an update is applied once.
                current.update_offset = update["update_id"] + 1
                db.commit()
            for reply in replies:
                if reply[0] == "answer":
                    self.client.answer_callback(reply[1], reply[2])
                    continue
                try:
                    self.client.send_message(*reply)
                except IntegrationError:
                    log.warning("Telegram reply was not delivered")
        heartbeat("")


def state(db, lock=False):
    query = select(TelegramState).where(TelegramState.id == 1)
    current = db.scalar(query.with_for_update() if lock else query)
    if current is None:
        current = TelegramState(id=1, update_offset=0)
        db.add(current)
        db.flush()
    return current


def heartbeat(error):
    with SessionLocal() as db:
        current = state(db, lock=True)
        current.seen_at = now()
        current.error = error
        db.commit()


def message_text(task):
    """Minimal content: the full description, reports and files stay in the cabinet."""
    lines = [f"ИТС НУ · задача № {task.id}", task.title, f"{KINDS[task.kind]} · {STATUSES[task.status]}"]
    if task.location:
        lines.append(f"Помещение: {task.location}")
    lines.append(f"Открыть: {settings().public_origin.rstrip('/')}/?task={task.id}")
    return "\n".join(lines)[:4000]


def request_notify(db, user, task, recipient_id, config):
    service.require_manager(user, task)
    try:
        config.check()
    except IntegrationError as exc:
        raise HTTPException(409, str(exc)) from None
    if recipient_id not in {task.assignee_id, task.reviewer_id, task.responsible_senior_id} - {None}:
        raise HTTPException(422, "Получатель должен быть исполнителем, проверяющим или ответственным")
    recipient = db.get(User, recipient_id)
    if not recipient or not recipient.active:
        raise HTTPException(422, "Сотрудник неактивен")
    if not db.get(TelegramLink, recipient_id):
        raise HTTPException(409, "Сотрудник не подключил Telegram")
    if db.scalar(
        select(IntegrationCommand.id).where(
            IntegrationCommand.kind == "telegram_message",
            IntegrationCommand.task_id == task.id,
            IntegrationCommand.recipient_id == recipient_id,
            IntegrationCommand.status.in_(["pending", "sending", "unknown"]),
        )
    ):
        raise HTTPException(409, "Сообщение этому сотруднику уже в очереди или требует решения")
    command = IntegrationCommand(
        kind="telegram_message",
        task_id=task.id,
        recipient_id=recipient_id,
        payload={"text": message_text(task)},
        created_by=user.id,
    )
    db.add(command)
    db.flush()
    service.record(
        db, user, task, "telegram_requested", {"command_id": command.id, "recipient_id": recipient_id}
    )
    return command


def run():  # pragma: no cover -- process entry point; the loop body is tested through Poller
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # httpx logs request URLs at INFO; the URL contains the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    config = TelegramSettings()
    try:
        config.check()
    except IntegrationError as exc:
        log.warning("Telegram poller idle: %s", exc)
        while True:
            time.sleep(3600)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock:
        while not lock.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": POLLER_LOCK}):
            time.sleep(30)
        poller = Poller(TelegramClient(config))
        while True:
            try:
                poller.poll_once()
            except TransientError as exc:
                heartbeat(str(exc))
                time.sleep(exc.retry_after or 5)
            except IntegrationError as exc:
                heartbeat(str(exc))
                time.sleep(60)
            except Exception as exc:  # noqa: BLE001 -- keep polling; the text may contain the token URL
                log.error("Telegram poller iteration failed: %s", type(exc).__name__)
                heartbeat("Внутренняя ошибка опроса Telegram; см. журнал сервиса")
                time.sleep(30)


if __name__ == "__main__":
    run()

"""GenericInterface adapter: ticket reads and the idempotent close command.

Paths, error codes and state names are configuration; they must be verified on the NU installation.
"""

import hashlib
import json
import time
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from .errors import IntegrationError, TransientError


class ImportFailure(IntegrationError):
    """Only static, safe messages: never expose upstream bodies or credential-bearing URLs."""


class TransientFailure(ImportFailure, TransientError):
    """Network, timeout, 429 or 5xx after the built-in retries: safe to try again later."""


class TicketUnavailable(ImportFailure):
    """Znuny refused this particular ticket (access/removal); other tickets are unaffected."""

    def __init__(self, code):
        super().__init__(f"Znuny не отдаёт обращение: {code}")
        self.code = code


class ZnunySettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="ZNUNY_", extra="ignore")
    enabled: bool = False
    contract_confirmed: bool = False
    instance: str = Field(default="nu", pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    base_url: str = ""
    username: str = ""
    password: SecretStr = SecretStr("")
    session_path: str = "/Session"
    search_path: str = "/Ticket/Search"
    detail_path: str = "/Ticket/{ticket_id}"
    queues: list[str] = Field(default_factory=lambda: ["NU EngineeringDesk"])
    timezone: str = "UTC"
    start_at: str = ""
    search_limit: int = Field(default=100, ge=2, le=10000)
    batch_size: int = Field(default=50, ge=1, le=100)
    auto_sync: bool = False
    interval_seconds: int = Field(default=300, ge=60)
    allow_http: bool = False
    location_field: str = ""
    asset_field: str = ""
    # TicketGet error codes that concern one ticket, not the account or session. Verify on NU.
    unavailable_codes: list[str] = Field(
        default_factory=lambda: ["TicketGet.AccessDenied", "TicketGet.NotValidTicketID"]
    )
    # One worker pass stops starting new HTTP calls after this budget (Celery soft limit is 240 s).
    pass_seconds: int = Field(default=150, ge=10, le=170)
    # Writing (closing tickets) is confirmed separately from the read contract.
    write_enabled: bool = False
    write_confirmed: bool = False
    update_path: str = "/Ticket/{ticket_id}"
    update_method: Literal["PATCH", "POST", "PUT"] = "PATCH"
    close_state: str = Field(default="closed successful", max_length=100)
    # Browser link to the agent interface, e.g. https://host/znuny/index.pl?Action=AgentTicketZoom;TicketID={ticket_id}
    agent_url: str = ""

    def validate_write(self):
        self.validate_connection()
        if not self.write_enabled:
            raise ImportFailure("Запись в Znuny выключена в настройках сервера")
        if not self.write_confirmed:
            raise ImportFailure("Администратор должен подтвердить контракт TicketUpdate")
        if not valid_path(self.update_path) or self.update_path.count("{ticket_id}") != 1:
            raise ImportFailure("Путь TicketUpdate должен начинаться с / и содержать {ticket_id}")
        if not self.close_state.strip():
            raise ImportFailure("Не задан статус закрытия Znuny")

    def ticket_link(self, ticket_id):
        parts = urlsplit(self.agent_url)
        if parts.scheme != "https" or not parts.hostname or self.agent_url.count("{ticket_id}") != 1:
            return None
        return self.agent_url.replace("{ticket_id}", str(int(ticket_id)))

    def validate_connection(self):
        if not self.enabled:
            raise ImportFailure("Импорт Znuny выключен в настройках сервера")
        if not self.contract_confirmed:
            raise ImportFailure("Администратор должен подтвердить контракт GenericInterface")
        parts = urlsplit(self.base_url)
        if (
            (parts.scheme != "https" and not (self.allow_http and parts.scheme == "http"))
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
        ):
            raise ImportFailure("Проверьте адрес Znuny: нужен HTTPS URL без учётных данных и параметров")
        if not self.username or not self.password.get_secret_value() or not self.queues:
            raise ImportFailure("Не заданы учётная запись или очереди Znuny")
        if not all(valid_path(path) for path in (self.session_path, self.search_path, self.detail_path)):
            raise ImportFailure("Проверьте пути операций GenericInterface")
        if self.detail_path.count("{ticket_id}") != 1:
            raise ImportFailure("Путь TicketGet должен содержать {ticket_id}")
        try:
            ZoneInfo(self.timezone)
            start = datetime.fromisoformat(self.start_at)
            if start.tzinfo is None or start >= datetime.now(UTC):
                raise ValueError
        except (ValueError, ZoneInfoNotFoundError):
            raise ImportFailure(
                "Задайте часовой пояс Znuny и начальную дату ISO 8601 с часовым поясом"
            ) from None

    def fingerprint(self):
        keys = [
            "instance",
            "base_url",
            "username",
            "session_path",
            "search_path",
            "detail_path",
            "queues",
            "timezone",
            "start_at",
            "location_field",
            "asset_field",
        ]
        return hashlib.sha256(
            json.dumps({key: getattr(self, key) for key in keys}, sort_keys=True).encode()
        ).hexdigest()


def valid_path(path):
    return (
        path.startswith("/")
        and not path.startswith("//")
        and not any(mark in path for mark in ("?", "#", ".."))
    )


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        if tag in {"br", "p", "div", "li"} and not self.hidden:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def identifier(value):
    if isinstance(value, bool) or not str(value).isdigit() or int(value) <= 0:
        raise ImportFailure("Znuny вернул некорректный TicketID")
    return str(int(value))


class ZnunyClient:
    def __init__(self, config, transport=None):
        config.validate_connection()
        self.config = config
        self.http = httpx.Client(timeout=20, follow_redirects=False, transport=transport)
        self.session = None

    def close(self):
        self.http.close()

    def request(self, method, path, accept_error=False, **kwargs):
        for attempt in range(3):
            try:
                with self.http.stream(method, self.config.base_url.rstrip("/") + path, **kwargs) as response:
                    if response.status_code == 429 or response.status_code >= 500:
                        if attempt == 2:
                            raise TransientFailure(
                                f"Znuny временно недоступен (HTTP {response.status_code}) после трёх попыток"
                            )
                        time.sleep(0.25 * 2**attempt)
                        continue
                    if response.status_code != 200:
                        raise ImportFailure(
                            f"Znuny вернул HTTP {response.status_code}; проверьте настройки и доступ"
                        )
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > 5_000_000:
                            raise ImportFailure("Ответ Znuny превышает допустимый размер")
                    data = json.loads(body)
                    if not isinstance(data, dict) or (data.get("Error") and not accept_error):
                        raise ImportFailure("Znuny отклонил операцию; проверьте доступ и контракт")
                    return data
            except (httpx.TransportError, json.JSONDecodeError, UnicodeDecodeError):
                if attempt == 2:
                    raise TransientFailure("Нет корректного ответа Znuny после трёх попыток") from None
                time.sleep(0.25 * 2**attempt)
        raise TransientFailure("Znuny временно недоступен")

    def connect(self):
        data = self.request(
            "POST",
            self.config.session_path,
            json={"UserLogin": self.config.username, "Password": self.config.password.get_secret_value()},
        )
        if not isinstance(data.get("SessionID"), str) or not data["SessionID"]:
            raise ImportFailure("Znuny не выдал SessionID")
        self.session = data["SessionID"]

    def search(self, start, end):
        zone = ZoneInfo(self.config.timezone)

        def stamp(value):
            return value.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S")

        data = self.request(
            "POST",
            self.config.search_path,
            json={
                "SessionID": self.session,
                "Queues": self.config.queues,
                "TicketLastChangeTimeNewerDate": stamp(start),
                "TicketLastChangeTimeOlderDate": stamp(end),
                "Limit": self.config.search_limit,
            },
        )
        ids = data.get("TicketID", data.get("TicketIDs"))
        if not isinstance(ids, list):
            raise ImportFailure("TicketSearch не вернул список TicketID / TicketIDs")
        return [identifier(value) for value in ids]

    def discover(self, start, end, state=None, deadline=None):
        """Return (ids, None) when complete, or (None, state) to resume after the time budget."""
        if state:
            pending = [(datetime.fromisoformat(a), datetime.fromisoformat(b)) for a, b in state["pending"]]
            found, calls = set(state["found"]), state["calls"]
        else:
            pending, found, calls = [(start, end)], set(), 0
        searched = 0
        # Time bounds may be exclusive. Overlap every partition by one second.
        while pending:
            # Always make progress: at least one search per pass.
            if deadline is not None and searched and time.monotonic() > deadline:
                return None, {
                    "pending": [[a.isoformat(), b.isoformat()] for a, b in pending],
                    "found": sorted(found, key=int),
                    "calls": calls,
                }
            left, right = pending.pop()
            calls += 1
            searched += 1
            if calls > 1024:
                raise ImportFailure("Слишком большой диапазон импорта; требуется сверить параметры поиска")
            ids = self.search(left - timedelta(seconds=1), right + timedelta(seconds=1))
            if len(ids) >= self.config.search_limit:
                if (right - left).total_seconds() <= 2:
                    raise ImportFailure(
                        "Достигнут лимит TicketSearch на минимальном интервале; импорт неполный, курсор не продвинут"
                    )
                middle = left + (right - left) / 2
                pending.extend([(left, middle), (middle, right)])
            else:
                found.update(ids)
                if len(found) > 100000:
                    raise ImportFailure("Диапазон содержит более 100000 обращений; импорт остановлен")
        return sorted(found, key=int), None

    def ticket(self, ticket_id):
        ticket_id = identifier(ticket_id)
        # The existing deployment uses GET TicketGet. Never log query strings containing SessionID.
        data = self.request(
            "GET",
            self.config.detail_path.replace("{ticket_id}", ticket_id),
            accept_error=True,
            params={
                "SessionID": self.session,
                "AllArticles": 1,
                "DynamicFields": 1,
                "Attachments": 0,
                "GetAttachmentContents": 0,
            },
        )
        if data.get("Error"):
            error = data["Error"]
            code = error.get("ErrorCode") if isinstance(error, dict) else None
            # Only whitelisted codes are echoed; anything else (auth, session) stops the pass.
            if code in self.config.unavailable_codes:
                raise TicketUnavailable(code)
            raise ImportFailure("Znuny отклонил операцию; проверьте доступ и контракт")
        tickets = data.get("Ticket")
        if not isinstance(tickets, list) or len(tickets) != 1 or not isinstance(tickets[0], dict):
            raise ImportFailure("TicketGet не вернул единственную карточку обращения")
        ticket = tickets[0]
        if identifier(ticket.get("TicketID")) != ticket_id:
            raise ImportFailure("TicketGet вернул другой TicketID")

        def value(key, limit=250):
            result = ticket.get(key)
            if result is None:
                return ""
            if not isinstance(result, (str, int)):
                raise ImportFailure("Некорректный формат поля TicketGet")
            return str(result)[:limit]

        articles = ticket.get("Article", [])
        if not isinstance(articles, list) or any(not isinstance(a, dict) for a in articles):
            raise ImportFailure("Некорректный список статей TicketGet")
        # Prefer the original customer article; do not publish arbitrary internal notes as the request.
        customer = [a for a in articles if a.get("SenderType") == "customer"]
        original = (customer or articles)[:1]
        description = str(original[0].get("Body") or "") if original else ""
        if (
            original
            and "html" in str(original[0].get("ContentType", original[0].get("MimeType", ""))).lower()
        ):
            parser = PlainText()
            parser.feed(description)
            description = "".join(parser.parts).strip()
        dynamic = ticket.get("DynamicField") or []
        if not isinstance(dynamic, list) or any(not isinstance(f, dict) for f in dynamic):
            raise ImportFailure("Некорректные DynamicField в TicketGet")
        fields = {f.get("Name"): f.get("Value") for f in dynamic if isinstance(f.get("Name"), str)}

        def dynamic_text(name):
            val = fields.get(name) if name else None
            return str(val)[:200] if isinstance(val, (str, int)) else ""

        return {
            "external_id": ticket_id,
            "number": value("TicketNumber", 100),
            "title": value("Title"),
            "description": description[:200000],
            "description_truncated": len(description) > 200000,
            "queue": value("Queue"),
            "service": value("Service"),
            "customer": value("CustomerUserID"),
            "state": value("State", 100),
            # Standard TicketGet field; routing uses it to skip closed/merged/removed history.
            "state_type": value("StateType", 100),
            "source_created": value("Created", 100),
            "source_changed": value("Changed", 100),
            "location": dynamic_text(self.config.location_field),
            "asset": dynamic_text(self.config.asset_field),
        }

    def close_ticket(self, ticket_id):
        """Set the configured closed state. State-only updates are idempotent, so a retry after an
        unknown outcome cannot duplicate anything. Returns the re-read ticket for verification."""
        ticket_id = identifier(ticket_id)
        data = self.request(
            self.config.update_method,
            self.config.update_path.replace("{ticket_id}", ticket_id),
            accept_error=True,
            json={
                "SessionID": self.session,
                "TicketID": ticket_id,
                "Ticket": {"State": self.config.close_state},
            },
        )
        if data.get("Error"):
            raise ImportFailure("Znuny отклонил закрытие; проверьте права и статус закрытия")
        if data.get("TicketID") is not None and identifier(data["TicketID"]) != ticket_id:
            raise ImportFailure("TicketUpdate вернул другой TicketID")
        return self.ticket(ticket_id)

    def is_closed(self, values):
        return values["state_type"] == "closed" or values["state"] == self.config.close_state

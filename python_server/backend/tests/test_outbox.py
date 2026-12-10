"""Closing a Znuny ticket through the outbox: permissions, verification, retries and recovery."""

import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select
from test_znuny import config, ticket_data

from app import main, outbox
from app.db import SessionLocal
from app.models import ExternalTicket, IntegrationAttempt, IntegrationCommand, Task, TaskEvent, now
from app.znuny import ZnunyClient

AGENT = "https://support.example.invalid/znuny/index.pl?Action=AgentTicketZoom;TicketID={ticket_id}"


def write_config(**kwargs):
    return config(write_enabled=True, write_confirmed=True, agent_url=AGENT, **kwargs)


class Znuny:
    """GenericInterface double: SessionCreate, TicketUpdate (PATCH) and TicketGet."""

    def __init__(self):
        self.updates = []
        self.state = ("open", "open")
        self.response = None
        self.applies = True

    def handler(self, request):
        if request.url.path.endswith("/Session"):
            return httpx.Response(200, json={"SessionID": "session-secret"})
        if request.method == "PATCH":
            self.updates.append(json.loads(request.content))
            if self.response is not None:
                return self.response
            if self.applies:
                self.state = ("closed successful", "closed")
            return httpx.Response(200, json={"TicketID": "7", "TicketNumber": "NU-7"})
        ticket = {"TicketID": "7", "TicketNumber": "NU-7", "Title": "Проверить контроллер"}
        ticket.update({"State": self.state[0], "StateType": self.state[1], "Article": []})
        return httpx.Response(200, json={"Ticket": [ticket]})

    def factory(self, cfg):
        return ZnunyClient(cfg, transport=httpx.MockTransport(self.handler))


@pytest.fixture
def znuny(monkeypatch):
    monkeypatch.setattr("app.znuny.time.sleep", lambda _: None)
    cfg = write_config()
    monkeypatch.setattr(main, "ZnunySettings", lambda: cfg)
    source = Znuny()
    source.config = cfg
    return source


def closable(seed, status="completed"):
    with SessionLocal() as db:
        ticket = ExternalTicket(instance="nu", **ticket_data(7))
        db.add(ticket)
        db.flush()
        task = Task(
            title="Проверить контроллер",
            direction_id=seed["b"],
            responsible_senior_id=seed["senior_b"],
            created_by=seed["senior_b"],
            external_ticket_id=ticket.id,
            external_primary=True,
            status=status,
        )
        db.add(task)
        db.commit()
        return ticket.id, task.id


def command(command_id):
    with SessionLocal() as db:
        item = db.get(IntegrationCommand, command_id)
        journal = db.scalars(
            select(IntegrationAttempt.outcome)
            .where(IntegrationAttempt.command_id == command_id)
            .order_by(IntegrationAttempt.id)
        ).all()
        return item, journal


def make_due(command_id):
    with SessionLocal() as db:
        db.get(IntegrationCommand, command_id).next_attempt_at = now() - timedelta(seconds=1)
        db.commit()


def run(source):
    outbox.process_outbox(source.config, source.factory, budget=30)


def test_close_requires_manager_finished_work_and_enabled_write(login, seed, znuny, monkeypatch):
    ticket_id, task_id = closable(seed, status="in_progress")
    b, a, engineer = login("senior_b"), login("senior_a"), login("engineer_b")
    path = f"/api/tasks/{task_id}/close-external"
    unfinished = b.post(path)
    assert unfinished.status_code == 409 and "завершите" in unfinished.json()["detail"]
    with SessionLocal() as db:
        db.get(Task, task_id).status = "completed"
        db.commit()
    assert a.post(path).status_code == 403
    assert engineer.post(path).status_code == 404
    monkeypatch.setattr(main, "ZnunySettings", lambda: config(agent_url=AGENT))
    disabled = b.post(path)
    assert disabled.status_code == 409 and "выключена" in disabled.json()["detail"]
    card = b.get(f"/api/tasks/{task_id}").json()
    assert "выключена" in card["external_close"]["blocker"]
    monkeypatch.setattr(main, "ZnunySettings", lambda: znuny.config)

    created = b.post(path)
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "pending"
    assert b.post(path).json()["detail"] == "Закрытие уже ожидает отправки"
    card = b.get(f"/api/tasks/{task_id}").json()
    assert card["external_close"]["command"]["status"] == "pending"
    assert card["external_close"]["blocker"] == "Закрытие уже ожидает отправки"
    assert card["external_ticket"]["agent_url"].endswith("TicketID=7")
    assert "external_close_requested" in [e["action"] for e in card["events"]]
    assert a.get(f"/api/tasks/{task_id}").json()["external_close"]["blocker"] is None
    [item] = b.get("/api/tasks").json()["items"]
    assert item["external_close_status"] == "pending"
    assert ticket_id


def test_outbox_closes_verifies_and_updates_local_ticket(login, seed, znuny):
    ticket_id, task_id = closable(seed)
    b = login("senior_b")
    command_id = b.post(f"/api/tasks/{task_id}/close-external").json()["id"]
    run(znuny)
    item, journal = command(command_id)
    assert item.status == "succeeded" and journal == ["succeeded"] and item.lease_until is None
    assert znuny.updates == [
        {"SessionID": "session-secret", "TicketID": "7", "Ticket": {"State": "closed successful"}}
    ]
    with SessionLocal() as db:
        ticket = db.get(ExternalTicket, ticket_id)
        assert (ticket.state, ticket.state_type) == ("closed successful", "closed")
        event = db.scalar(select(TaskEvent).where(TaskEvent.action == "external_closed"))
        assert event.actor_id is None and event.task_id == task_id
    card = b.get(f"/api/tasks/{task_id}").json()
    assert card["external_close"]["blocker"] == "Обращение уже закрыто в Znuny"
    assert card["status"] == "completed"


def test_transient_failure_backs_off_then_succeeds(login, seed, znuny):
    _, task_id = closable(seed)
    command_id = login("senior_b").post(f"/api/tasks/{task_id}/close-external").json()["id"]
    znuny.response = httpx.Response(503, text="session-secret")
    run(znuny)
    item, journal = command(command_id)
    assert (item.status, item.attempts, journal) == ("pending", 1, ["retry"])
    assert item.next_attempt_at > now() and "временно" in item.last_error
    assert "secret" not in item.last_error
    run(znuny)
    assert command(command_id)[1] == ["retry"]
    znuny.response = None
    make_due(command_id)
    run(znuny)
    item, journal = command(command_id)
    assert item.status == "succeeded" and journal == ["retry", "succeeded"]


def test_attempt_limit_turns_retries_into_visible_failure(login, seed, znuny):
    _, task_id = closable(seed)
    command_id = login("senior_b").post(f"/api/tasks/{task_id}/close-external").json()["id"]
    znuny.response = httpx.Response(503)
    for _ in range(outbox.MAX_ATTEMPTS):
        make_due(command_id)
        run(znuny)
    item, journal = command(command_id)
    assert item.status == "failed" and journal == ["retry"] * outbox.MAX_ATTEMPTS
    with SessionLocal() as db:
        assert db.scalar(select(TaskEvent).where(TaskEvent.action == "external_command_failed"))


def test_rejection_fails_and_can_be_retried_or_cancelled(login, seed, znuny):
    _, task_id = closable(seed)
    b, a, admin = login("senior_b"), login("senior_a"), login("admin")
    command_id = b.post(f"/api/tasks/{task_id}/close-external").json()["id"]
    body = {"Error": {"ErrorCode": "TicketUpdate.AccessDenied", "ErrorMessage": "session-secret"}}
    znuny.response = httpx.Response(200, json=body)
    run(znuny)
    item, journal = command(command_id)
    assert item.status == "failed" and journal == ["failed"] and "secret" not in item.last_error
    assert a.post(f"/api/integration-commands/{command_id}/retry").status_code == 403
    retried = b.post(f"/api/integration-commands/{command_id}/retry")
    assert retried.status_code == 200 and retried.json()["status"] == "pending"
    assert retried.json()["attempts"] == 0
    assert admin.post(f"/api/integration-commands/{command_id}/cancel").json()["status"] == "cancelled"
    assert b.post(f"/api/integration-commands/{command_id}/cancel").status_code == 409
    # Nothing is in flight any more: a new close request is allowed.
    assert b.post(f"/api/tasks/{task_id}/close-external").status_code == 201


def test_update_accepted_but_not_closed_is_a_failure(login, seed, znuny):
    _, task_id = closable(seed)
    command_id = login("senior_b").post(f"/api/tasks/{task_id}/close-external").json()["id"]
    znuny.applies = False
    run(znuny)
    item, _ = command(command_id)
    assert item.status == "failed" and "не закрыто" in item.last_error


def test_interrupted_attempt_is_repeated_with_verification(login, seed, znuny):
    _, task_id = closable(seed)
    command_id = login("senior_b").post(f"/api/tasks/{task_id}/close-external").json()["id"]
    claimed = outbox.claim()
    assert claimed[0] == command_id and command(command_id)[0].status == "sending"
    with SessionLocal() as db:
        db.get(IntegrationCommand, command_id).lease_until = now() - timedelta(seconds=1)
        db.commit()
    run(znuny)
    item, journal = command(command_id)
    # Closing is idempotent: an unknown outcome is simply repeated later, never left hanging.
    assert item.status == "pending" and journal == ["unknown"]
    # The original worker finishing late only writes its journal entry.
    outbox.execute(*claimed, znuny.config, znuny.factory)
    assert command(command_id)[0].status == "pending"
    make_due(command_id)
    run(znuny)
    item, journal = command(command_id)
    assert item.status == "succeeded" and journal == ["succeeded", "succeeded"]


def test_claims_skip_rows_locked_by_another_worker(login, seed, znuny):
    _, task_id = closable(seed)
    first = login("senior_b").post(f"/api/tasks/{task_id}/close-external").json()["id"]
    with SessionLocal() as db:
        ticket = ExternalTicket(instance="nu", **ticket_data(8))
        db.add(ticket)
        db.flush()
        second = IntegrationCommand(kind="znuny_close", external_ticket_id=ticket.id, payload={})
        db.add(second)
        db.commit()
        second = second.id
    with SessionLocal() as other:
        other.scalar(select(IntegrationCommand).where(IntegrationCommand.id == first).with_for_update())
        assert outbox.claim()[0] == second
        assert outbox.claim() is None


def test_journal_is_visible_to_admin_and_task_manager_only(login, seed, znuny):
    _, task_id = closable(seed)
    b, a, admin = login("senior_b"), login("senior_a"), login("admin")
    command_id = b.post(f"/api/tasks/{task_id}/close-external").json()["id"]
    znuny.response = httpx.Response(200, json={"Error": {"ErrorCode": "X"}})
    run(znuny)
    assert b.get("/api/integration-commands").status_code == 403
    attention = admin.get("/api/integration-commands?attention=true").json()
    assert attention["total"] == 1 and attention["items"][0]["status"] == "failed"
    detail = b.get(f"/api/integration-commands/{command_id}").json()
    assert [row["outcome"] for row in detail["journal"]] == ["failed"]
    assert a.get(f"/api/integration-commands/{command_id}").status_code == 403


def test_agent_link_requires_https_template():
    assert config(agent_url="http://host/?TicketID={ticket_id}").ticket_link("5") is None
    assert config(agent_url="https://host/index.pl").ticket_link("5") is None
    assert write_config().ticket_link("5").endswith("TicketID=5")

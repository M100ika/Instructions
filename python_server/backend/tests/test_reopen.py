"""A ticket reopened or closed in Znuny: visible in history and the inbox, local work untouched."""

from sqlalchemy import select
from test_outbox import write_config
from test_znuny import FakeSource, config, queue, ticket_data

from app import imports, main
from app.db import SessionLocal
from app.models import ExternalTicket, Task, TaskEvent


class Source(FakeSource):
    def __init__(self):
        super().__init__(1)
        self.state_type = "open"

    def ticket(self, ticket_id):
        state = "closed successful" if self.state_type == "closed" else "open"
        return ticket_data(ticket_id, state=state, state_type=self.state_type)


def sync(cfg, source, seed, state_type):
    source.state_type = state_type
    queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)


def set_status(task_id, status, report=""):
    with SessionLocal() as db:
        task = db.get(Task, task_id)
        task.status = status
        task.report = report
        db.commit()


def history(task_id):
    with SessionLocal() as db:
        return [
            (e.action, e.actor_id, e.details.get("work_finished"))
            for e in db.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id))
        ]


def test_reopen_after_finished_work_returns_to_inbox(login, seed, monkeypatch):
    cfg, source = config(), Source()
    sync(cfg, source, seed, "open")
    a, b = login("senior_a"), login("senior_b")
    body = {"direction_id": seed["a"], "responsible_senior_id": seed["senior_a"], "reason": "Электрика"}
    first = a.post("/api/external-tickets/1/dispatch", json=body).json()["id"]
    set_status(first, "completed", "Щит отремонтирован")

    sync(cfg, source, seed, "closed")
    assert history(first)[-1] == ("external_closed_outside", None, True)
    assert a.get("/api/external-tickets").json()["total"] == 0

    sync(cfg, source, seed, "open")
    assert history(first)[-1] == ("external_reopened", None, True)
    inbox = a.get("/api/external-tickets").json()
    assert inbox["total"] == 1 and inbox["items"][0]["reopened_at"]
    card = a.get("/api/external-tickets/1").json()
    assert card["can_dispatch"] is True
    assert card["tasks"] == [{"id": first, "status": "completed", "primary": True}]

    again = {
        "direction_id": seed["b"],
        "responsible_senior_id": seed["senior_b"],
        "reason": "Повторная жалоба",
    }
    created = b.post("/api/external-tickets/1/dispatch", json=again)
    assert created.status_code == 201, created.text
    second = created.json()["id"]
    assert b.post("/api/external-tickets/1/dispatch", json=again).status_code == 409
    assert a.get("/api/external-tickets").json()["total"] == 0
    with SessionLocal() as db:
        old, new = db.get(Task, first), db.get(Task, second)
        assert (old.status, old.report, old.external_primary) == ("completed", "Щит отремонтирован", True)
        assert (new.external_primary, new.direction_id, new.status) == (False, seed["b"], "new")
        assert db.scalar(select(ExternalTicket.reopened_at)) is None
    assert history(second)[0][0] == "created"

    # Closing is available from any linked task once all of them are finished.
    monkeypatch.setattr(main, "ZnunySettings", lambda: write_config())
    path = f"/api/tasks/{second}/close-external"
    assert "завершите" in b.post(path).json()["detail"]
    set_status(second, "completed")
    assert b.post(path).status_code == 201


def test_state_changes_during_work_are_only_noted(login, seed):
    cfg, source = config(), Source()
    sync(cfg, source, seed, "open")
    senior = login("senior_a")
    body = {"direction_id": seed["a"], "responsible_senior_id": seed["senior_a"], "reason": "Электрика"}
    task_id = senior.post("/api/external-tickets/1/dispatch", json=body).json()["id"]
    set_status(task_id, "in_progress")
    sync(cfg, source, seed, "closed")
    sync(cfg, source, seed, "open")
    # Work is still going on: history shows both changes, nothing returns to the inbox.
    assert history(task_id)[-2:] == [
        ("external_closed_outside", None, False),
        ("external_reopened", None, False),
    ]
    assert senior.get("/api/external-tickets").json()["total"] == 0
    with SessionLocal() as db:
        assert db.scalar(select(ExternalTicket.reopened_at)) is None
        assert db.get(Task, task_id).status == "in_progress"

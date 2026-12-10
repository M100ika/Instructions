"""Slow sources, resumable discovery and tickets Znuny refuses must not stall the import."""

import json
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select
from test_znuny import FakeSource, config, queue

from app import imports, main
from app.db import SessionLocal
from app.models import ExternalTicket, SyncRun, SyncState, Task, now
from app.znuny import ImportFailure, TicketUnavailable, ZnunyClient


class Clock:
    def __init__(self):
        self.value = 1000.0

    def __call__(self):
        return self.value


class Refusing(FakeSource):
    def __init__(self, count, refused=()):
        super().__init__(count)
        self.refused = set(refused)

    def ticket(self, ticket_id):
        if ticket_id in self.refused:
            raise TicketUnavailable("TicketGet.AccessDenied")
        return super().ticket(ticket_id)


def run_state(run_id):
    with SessionLocal() as db:
        run = db.get(SyncRun, run_id)
        return run, db.get(SyncState, run.instance)


def process_again(cfg, source, run_id):
    with SessionLocal() as db:
        db.get(SyncRun, run_id).next_attempt_at = now() - timedelta(seconds=1)
        db.commit()
    imports.process_import(cfg, lambda _: source)


def test_discovery_resumes_from_saved_partitions():
    times = {str(n): datetime(2026, 1, 1, n, tzinfo=UTC) for n in range(1, 7)}
    calls = []

    def handler(request):
        calls.append(request)
        body = json.loads(request.content)
        bounds = [
            datetime.strptime(body[key], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
            for key in ("TicketLastChangeTimeNewerDate", "TicketLastChangeTimeOlderDate")
        ]
        return httpx.Response(
            200, json={"TicketIDs": [k for k, v in times.items() if bounds[0] < v < bounds[1]][:2]}
        )

    client = ZnunyClient(config(search_limit=2), transport=httpx.MockTransport(handler))
    start, end = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)
    complete, _ = client.discover(start, end)
    total = len(calls)
    calls.clear()
    ids, state, passes = None, None, 0
    while ids is None:
        # Expired budget: exactly one search per pass; the state survives a JSON round trip (DB).
        ids, state = client.discover(start, end, state, deadline=time.monotonic() - 1)
        state = json.loads(json.dumps(state)) if state else None
        passes += 1
    assert ids == complete == list(times)
    assert passes == len(calls) == total > 1
    client.close()


def test_pass_budget_resumes_without_counting_failures(seed, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(imports, "monotonic", clock)
    cfg = config(pass_seconds=150)

    class Slow(FakeSource):
        def ticket(self, ticket_id):
            clock.value += 60
            return super().ticket(ticket_id)

    source = Slow(7)
    run_id = queue(cfg, seed["admin"])
    for processed in (3, 6):
        imports.process_import(cfg, lambda _: source)
        run, state = run_state(run_id)
        assert (run.processed, run.status, run.attempts, run.error) == (processed, "running", 0, "")
        assert state.cursor is None
    imports.process_import(cfg, lambda _: source)
    run, state = run_state(run_id)
    assert run.status == "succeeded" and state.cursor == run.range_end


def test_unfinished_discovery_is_saved_as_progress(seed):
    cfg = config()

    class Partial(FakeSource):
        def discover(self, start, end, state=None, deadline=None):
            if state is None:
                return None, {"pending": [], "found": ["1"], "calls": 1}
            return state["found"], None

    source = Partial(1)
    run_id = queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    run, _ = run_state(run_id)
    assert run.status == "running" and run.attempts == 0 and run.discovery["found"] == ["1"]
    imports.process_import(cfg, lambda _: source)
    run, _ = run_state(run_id)
    assert run.status == "succeeded" and run.discovery is None and run.pending_ids == ["1"]


def test_refused_known_ticket_is_marked_and_does_not_block(login, seed, monkeypatch):
    cfg = config()
    monkeypatch.setattr(main, "ZnunySettings", lambda: cfg)
    source = Refusing(3)
    queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    senior, admin = login("senior_a"), login("admin")
    body = {"direction_id": seed["a"], "responsible_senior_id": seed["senior_a"], "reason": "Электрика"}
    task_id = senior.post("/api/external-tickets/2/dispatch", json=body).json()["id"]

    source.refused = {"2"}
    run_id = queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    run, state = run_state(run_id)
    assert run.status == "succeeded" and state.cursor == run.range_end
    card = senior.get("/api/external-tickets/2").json()
    assert card["unavailable_since"] and card["unavailable_reason"] == "TicketGet.AccessDenied"
    assert senior.get(f"/api/tasks/{task_id}").json()["status"] == "new"
    assert admin.get("/api/integrations/znuny").json()["unavailable"] == 1

    source.refused = set()
    queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    card = senior.get("/api/external-tickets/2").json()
    assert card["unavailable_since"] is None and card["unavailable_reason"] == ""
    assert admin.get("/api/integrations/znuny").json()["unavailable"] == 0


def test_refused_new_ticket_is_revisited_until_available(seed):
    cfg = config()
    source = Refusing(3, {"3"})
    run_id = queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    run, state = run_state(run_id)
    assert run.status == "succeeded" and state.retry_ids == ["3"]
    source.refused, source.count = set(), 0
    queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(ExternalTicket)) == 3
        assert db.get(SyncState, cfg.instance).retry_ids == []


def test_long_refusal_streak_stops_instead_of_marking_everything(seed):
    cfg = config()
    source = Refusing(12, {str(n) for n in range(1, 13)})
    run_id = queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    run, state = run_state(run_id)
    assert run.status == "retry" and "подряд" in run.error
    assert (run.processed, run.refused_streak, run.attempts) == (9, 9, 1)
    assert state.cursor is None and len(state.retry_ids) == 9
    process_again(cfg, source, run_id)
    process_again(cfg, source, run_id)
    run, state = run_state(run_id)
    assert run.status == "failed" and run.processed == 9 and state.cursor is None
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Task)) == 0


@pytest.mark.parametrize(
    "code, per_ticket", [("TicketGet.AccessDenied", True), ("TicketGet.AuthFail", False)]
)
def test_ticketget_error_codes(code, per_ticket):
    body = {"Error": {"ErrorCode": code, "ErrorMessage": "secret-test-only"}}
    client = ZnunyClient(config(), transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body)))
    with pytest.raises(ImportFailure) as error:
        client.ticket("5")
    assert isinstance(error.value, TicketUnavailable) is per_ticket
    assert "secret-test-only" not in str(error.value)
    client.close()

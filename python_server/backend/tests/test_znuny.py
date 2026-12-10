import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select

from app import imports, main
from app.db import SessionLocal
from app.models import ExternalTicket, SyncRun, SyncState, Task, now
from app.znuny import ImportFailure, ZnunyClient, ZnunySettings


def config(**kwargs):
    return ZnunySettings(
        enabled=True,
        contract_confirmed=True,
        base_url="https://znuny.invalid/service",
        username="test",
        password="secret-test-only",
        start_at="2026-01-01T00:00:00+00:00",
        **kwargs,
    )


def ticket_data(number, title="Проверить контроллер", state="open", state_type="open"):
    return {
        "external_id": str(number),
        "number": f"NU-{number}",
        "title": title,
        "description": "Исходное описание",
        "description_truncated": False,
        "queue": "NU EngineeringDesk",
        "service": "АСУ",
        "customer": "requester@example.invalid",
        "state": state,
        "state_type": state_type,
        "source_created": "2026-01-01 01:00:00",
        "source_changed": "2026-01-02 01:00:00",
        "location": "Lab 1",
        "asset": "Controller",
    }


class FakeSource:
    def __init__(self, count=65):
        self.count = count
        self.fail_id = None
        self.title = "Проверить контроллер"
        self.state = "open"

    def connect(self):
        pass

    def close(self):
        pass

    def discover(self, start, end, state=None, deadline=None):
        return [str(n) for n in range(1, self.count + 1)], None

    def ticket(self, ticket_id):
        if ticket_id == self.fail_id:
            raise ImportFailure("Тестовый временный сбой")
        return ticket_data(ticket_id, self.title, self.state)


def queue(cfg, actor):
    with SessionLocal() as db:
        run = imports.enqueue(db, cfg, actor)
        db.commit()
        return run.id


def test_adapter_contract_and_plain_text():
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/Session"):
            assert json.loads(request.content)["Password"] == "secret-test-only"
            return httpx.Response(200, json={"SessionID": "session-secret"})
        if request.url.path.endswith("/Search"):
            body = json.loads(request.content)
            assert body["Queues"] == ["NU EngineeringDesk"] and "States" not in body
            assert "SessionID" not in request.url.query.decode()
            return httpx.Response(200, json={"TicketID": list(range(1, 66))})
        assert request.url.params["Attachments"] == "0"
        return httpx.Response(
            200,
            json={
                "Ticket": [
                    {
                        "TicketID": "1",
                        "TicketNumber": "1001",
                        "Title": "АСУ",
                        "StateType": "open",
                        "Article": [
                            {
                                "SenderType": "customer",
                                "ContentType": "text/html",
                                "Body": "<p>Описание &amp; детали</p><script>secret()</script>",
                            }
                        ],
                        "DynamicField": [{"Name": "Room", "Value": "5.10"}],
                    }
                ]
            },
        )

    client = ZnunyClient(config(location_field="Room"), transport=httpx.MockTransport(handler))
    client.connect()
    ids, _ = client.discover(datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 3, tzinfo=UTC))
    assert len(ids) == 65
    result = client.ticket("1")
    assert result["description"] == "Описание & детали"
    assert result["location"] == "5.10"
    assert result["state_type"] == "open"
    assert len(calls) == 3
    client.close()


def test_search_partitions_saturated_ranges():
    times = {str(n): datetime(2026, 1, 1, n, tzinfo=UTC) for n in range(1, 7)}

    def handler(request):
        body = json.loads(request.content)
        start = datetime.strptime(body["TicketLastChangeTimeNewerDate"], "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=UTC
        )
        end = datetime.strptime(body["TicketLastChangeTimeOlderDate"], "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=UTC
        )
        return httpx.Response(
            200, json={"TicketIDs": [key for key, stamp in times.items() if start < stamp < end][:2]}
        )

    client = ZnunyClient(config(search_limit=2), transport=httpx.MockTransport(handler))
    ids, _ = client.discover(datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC))
    assert ids == list(times)
    client.close()


def test_saturated_second_fails_instead_of_claiming_complete():
    client = ZnunyClient(
        config(search_limit=2),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"TicketID": [1, 2]})),
    )
    with pytest.raises(ImportFailure, match="лимит"):
        client.discover(datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, 0, 0, 1, tzinfo=UTC))
    client.close()


@pytest.mark.parametrize("body", [{"Error": {"ErrorMessage": "secret-test-only"}}, {"wrong": []}])
def test_malformed_source_never_treated_as_empty(body):
    client = ZnunyClient(
        config(), transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    )
    with pytest.raises(ImportFailure) as error:
        client.search(now() - timedelta(days=1), now())
    assert "secret-test-only" not in str(error.value)
    client.close()


def test_http_error_is_redacted_and_retried(monkeypatch):
    calls = []
    monkeypatch.setattr("app.znuny.time.sleep", lambda _: None)

    def handler(request):
        calls.append(request)
        return httpx.Response(503, text="secret-test-only/session-secret")

    client = ZnunyClient(config(), transport=httpx.MockTransport(handler))
    with pytest.raises(ImportFailure) as error:
        client.connect()
    assert len(calls) == 3 and "secret" not in str(error.value)
    client.close()


def test_import_over_50_resume_and_deduplicate(seed):
    cfg = config(batch_size=40)
    source = FakeSource()
    run_id = queue(cfg, seed["admin"])
    assert queue(cfg, seed["admin"]) == run_id
    imports.process_import(cfg, lambda _: source)
    with SessionLocal() as db:
        assert db.get(SyncRun, run_id).processed == 40
        assert db.get(SyncState, cfg.instance).cursor is None
    imports.process_import(cfg, lambda _: source)
    with SessionLocal() as db:
        assert db.get(SyncRun, run_id).status == "succeeded"
        assert db.scalar(select(func.count()).select_from(ExternalTicket)) == 65
    queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    imports.process_import(cfg, lambda _: source)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(ExternalTicket)) == 65


def test_partial_failure_keeps_cursor_and_resumes(seed):
    cfg = config()
    source = FakeSource(4)
    source.fail_id = "3"
    run_id = queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    with SessionLocal() as db:
        run = db.get(SyncRun, run_id)
        assert run.processed == 2 and run.status == "retry"
        assert db.get(SyncState, cfg.instance).cursor is None
        run.next_attempt_at = now() - timedelta(seconds=1)
        db.commit()
    source.fail_id = None
    imports.process_import(cfg, lambda _: source)
    with SessionLocal() as db:
        assert db.get(SyncRun, run_id).status == "succeeded"
        assert db.scalar(select(func.count()).select_from(ExternalTicket)) == 4


def test_dispatch_permissions_and_source_updates_preserve_work(login, seed):
    cfg = config()
    source = FakeSource(1)
    queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    senior, engineer = login("senior_a"), login("engineer_b")
    assert engineer.get("/api/external-tickets").status_code == 403
    ticket = senior.get("/api/external-tickets").json()["items"][0]
    path = f"/api/external-tickets/{ticket['id']}/dispatch"
    body = {"direction_id": seed["b"], "responsible_senior_id": seed["senior_b"], "reason": "Проблема в АСУ"}
    assert engineer.post(path, json=body).status_code == 403
    result = senior.post(path, json=body)
    assert result.status_code == 201, result.text
    task_id = result.json()["id"]
    assert senior.post(path, json=body).status_code == 409
    assert senior.get("/api/external-tickets").json()["total"] == 0
    assert engineer.get(f"/api/tasks/{task_id}").status_code == 404
    b = login("senior_b")
    result = b.post(f"/api/tasks/{task_id}/assign", json={"version": 1, "assignee_id": seed["engineer_b"]})
    assert result.status_code == 200
    with SessionLocal() as db:
        task = db.get(Task, task_id)
        task.report = "Локальный отчёт"
        db.commit()
        version = task.version
    source.title = "Тема изменена в Znuny"
    source.state = "closed successful"
    source.count = 0
    # Even after leaving the search queue, a known ID is revisited.
    queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    task = engineer.get(f"/api/tasks/{task_id}").json()
    assert task["external_ticket"]["state"] == "closed successful"
    assert task["external_ticket"]["title"] == source.title
    assert task["title"] == "Проверить контроллер" and task["report"] == "Локальный отчёт"
    assert task["status"] == "assigned" and task["version"] == version


def test_sync_api_only_admin_no_external_io(login, seed, monkeypatch):
    cfg = config()
    monkeypatch.setattr(main, "ZnunySettings", lambda: cfg)
    assert login("senior_a").post("/api/integrations/znuny/sync", json={}).status_code == 403
    admin = login("admin")
    one = admin.post("/api/integrations/znuny/sync", json={})
    two = admin.post("/api/integrations/znuny/sync", json={})
    assert one.status_code == 202 and one.json()["id"] == two.json()["id"]
    assert "password" not in admin.get("/api/integrations/znuny").text


def test_disabled_config_cannot_create_import(login):
    admin = login("admin")
    assert admin.post("/api/integrations/znuny/sync", json={}).status_code == 409
    assert admin.get("/api/integrations/znuny").json()["ready"] is False


def test_changed_source_cannot_reuse_cursor(seed):
    cfg = config()
    queue(cfg, seed["admin"])
    changed = cfg.model_copy(update={"queues": ["Different queue"]})
    with SessionLocal() as db, pytest.raises(ImportFailure, match="Параметры"):
        imports.enqueue(db, changed, seed["admin"])

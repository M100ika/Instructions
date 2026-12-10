from sqlalchemy import func, select
from test_znuny import FakeSource, config, queue, ticket_data

from app import imports, routing
from app.db import SessionLocal
from app.models import ExternalTicket, RoutingRule, Task, TaskEvent


def add_ticket(number, queue="NU EngineeringDesk", service="АСУ", state_type="open"):
    with SessionLocal() as db:
        item = ExternalTicket(
            instance="nu",
            **{
                **ticket_data(number),
                "queue": queue,
                "service": service,
                "state_type": state_type,
                "state": "closed successful" if state_type == "closed" else "open",
            },
        )
        db.add(item)
        db.commit()
        return item.id


def rule(client, direction, senior, queue="", service="АСУ"):
    body = {"queue": queue, "service": service, "direction_id": direction, "responsible_senior_id": senior}
    return client.post("/api/routing-rules", json=body)


def tasks_for(ticket_id):
    with SessionLocal() as db:
        return list(db.scalars(select(Task).where(Task.external_ticket_id == ticket_id)))


def test_rule_management_is_admin_only_and_validated(login, seed):
    senior, admin = login("senior_a"), login("admin")
    assert senior.get("/api/routing-rules").status_code == 403
    assert rule(senior, seed["b"], seed["senior_b"]).status_code == 403
    created = rule(admin, seed["b"], seed["senior_b"])
    assert created.status_code == 201, created.text
    assert created.json()["routed"] == 0
    assert rule(admin, seed["b"], seed["senior_b"]).status_code == 409
    assert rule(admin, seed["b"], seed["senior_b"], service="").status_code == 422
    # Recipient must be an active senior of the target direction.
    assert rule(admin, seed["b"], seed["senior_a"], queue="Q").status_code == 422
    assert rule(admin, seed["b"], seed["engineer_b"], queue="Q").status_code == 422
    item = created.json()["rule"]
    path = f"/api/routing-rules/{item['id']}"
    update = {
        "queue": "",
        "service": "АСУ",
        "direction_id": seed["b"],
        "responsible_senior_id": seed["senior_b"],
        "active": False,
        "version": item["version"] + 1,
    }
    assert admin.post(path, json=update).status_code == 409
    disabled = admin.post(path, json={**update, "version": item["version"]})
    assert disabled.status_code == 200 and disabled.json()["rule"]["active"] is False
    # The key of a disabled rule can be reused.
    assert rule(admin, seed["a"], seed["senior_a"]).status_code == 201
    listed = admin.get("/api/routing-rules").json()
    assert [r["active"] for r in listed["items"]] == [True, False]


def test_saving_rule_routes_waiting_open_tickets_once(login, seed):
    admin = login("admin")
    open_id = add_ticket(1)
    closed_id = add_ticket(2, state_type="closed")
    other_id = add_ticket(3, service="Электрика")
    created = rule(admin, seed["b"], seed["senior_b"])
    assert created.json()["routed"] == 1
    [task] = tasks_for(open_id)
    assert (task.direction_id, task.responsible_senior_id, task.status) == (
        seed["b"],
        seed["senior_b"],
        "new",
    )
    assert task.created_by is None and task.external_primary
    assert tasks_for(closed_id) == [] and tasks_for(other_id) == []
    # A second active rule re-applies routing without duplicating the primary task.
    assert rule(admin, seed["a"], seed["senior_a"], queue="Other queue").json()["routed"] == 0
    assert len(tasks_for(open_id)) == 1

    b, engineer = login("senior_b"), login("engineer_b")
    card = b.get(f"/api/tasks/{task.id}").json()
    [event] = card["events"]
    assert event["actor_id"] is None
    assert event["details"]["rule_service"] == "АСУ" and event["details"]["rule_id"]
    assert engineer.get(f"/api/tasks/{task.id}").status_code == 404
    assigned = b.post(f"/api/tasks/{task.id}/assign", json={"version": 1, "assignee_id": seed["engineer_b"]})
    assert assigned.status_code == 200, assigned.text
    assert engineer.get(f"/api/tasks/{task.id}").status_code == 200
    assert engineer.get("/api/users").status_code == 200

    inbox = {t["id"]: t for t in b.get("/api/external-tickets").json()["items"]}
    assert set(inbox) == {closed_id, other_id}
    assert inbox[closed_id]["route"]["status"] == "not_open"
    assert inbox[closed_id]["route"]["direction_id"] == seed["b"]
    assert inbox[other_id]["route"] == {
        "status": "no_rule",
        "reason": routing.REASONS["no_rule"],
        "rule_id": None,
        "direction_id": None,
        "responsible_senior_id": None,
    }
    assert b.get(f"/api/external-tickets/{closed_id}").json()["route"]["status"] == "not_open"


def test_most_specific_rule_wins_and_conflicts_stay_manual(seed):
    add_ticket(1, queue="Q1", service="АСУ")
    with SessionLocal() as db:
        ticket = db.scalar(select(ExternalTicket))

        def add(queue, service, direction, senior):
            db.add(
                RoutingRule(
                    queue=queue,
                    service=service,
                    direction_id=seed[direction],
                    responsible_senior_id=seed[senior],
                    created_by=seed["admin"],
                )
            )
            db.flush()
            return routing.Router(db).resolve(ticket)

        assert add("Q1", "", "a", "senior_a").status == "ready"
        assert add("", "АСУ", "b", "senior_b").status == "ambiguous"
        specific = add("Q1", "АСУ", "b", "senior_b")
        assert specific.status == "ready" and specific.rule.queue == "Q1" and specific.rule.service == "АСУ"
        db.rollback()


def test_unavailable_senior_blocks_routing(login, seed):
    admin = login("admin")
    assert rule(admin, seed["b"], seed["senior_b"]).status_code == 201
    assert admin.post(f"/api/users/{seed['senior_b']}/active", json={"active": False}).status_code == 200
    ticket_id = add_ticket(1)
    with SessionLocal() as db:
        assert routing.apply_rules(db) == 0
        db.commit()
    route = admin.get(f"/api/external-tickets/{ticket_id}").json()["route"]
    assert route["status"] == "senior_unavailable"
    assert tasks_for(ticket_id) == []


class MixedSource(FakeSource):
    def __init__(self):
        super().__init__(3)
        self.closed = {"2"}

    def ticket(self, ticket_id):
        closed = ticket_id in self.closed
        return ticket_data(ticket_id, state_type="closed" if closed else "open")


def test_import_routes_open_tickets_once_and_respects_manual_dispatch(login, seed):
    admin, senior = login("admin"), login("senior_a")
    assert rule(admin, seed["b"], seed["senior_b"]).status_code == 201
    cfg = config()
    source = MixedSource()
    queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    with SessionLocal() as db:
        routed = db.scalars(select(Task).join(ExternalTicket)).all()
        assert sorted(t.external_ticket_id for t in routed) == [1, 3]
        assert db.scalar(select(func.count()).select_from(TaskEvent).where(TaskEvent.actor_id.is_(None))) == 2
    # Ticket 2 was closed; a senior sends it manually once it reopens.
    source.closed = set()
    body = {
        "direction_id": seed["a"],
        "responsible_senior_id": seed["senior_a"],
        "reason": "Решение старшего",
    }
    assert senior.post("/api/external-tickets/2/dispatch", json=body).status_code == 201
    queue(cfg, seed["admin"])
    imports.process_import(cfg, lambda _: source)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Task)) == 3
        manual = db.scalar(select(Task).where(Task.external_ticket_id == 2))
        assert (manual.direction_id, manual.created_by) == (seed["a"], seed["senior_a"])

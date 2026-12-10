"""Editing employees and passwords: guards for open work, routing rules and sessions."""

from conftest import PASSWORD, create
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import SessionLocal
from app.main import app
from app.models import AuditEvent, RoutingRule, Task


def edit(client, user_id, **body):
    return client.post(f"/api/users/{user_id}", json=body)


def test_admin_edits_role_directions_and_name(login, seed):
    admin, senior = login("admin"), login("senior_a")
    body = {"full_name": "Инженер А", "role": "engineer", "direction_ids": [seed["a"], seed["b"]]}
    assert senior.post(f"/api/users/{seed['engineer_a']}", json=body).status_code == 403
    result = edit(admin, seed["engineer_a"], **body)
    assert result.status_code == 200, result.text
    assert sorted(result.json()["direction_ids"]) == sorted([seed["a"], seed["b"]])
    # Membership takes effect at once: the other direction's senior may assign the engineer.
    task = create(login("senior_b"), seed["b"])
    assigned = login("senior_b").post(
        f"/api/tasks/{task['id']}/assign", json={"version": 1, "assignee_id": seed["engineer_a"]}
    )
    assert assigned.status_code == 200, assigned.text
    with SessionLocal() as db:
        audit = db.scalar(select(AuditEvent).where(AuditEvent.action == "user_updated"))
        assert audit.details["before"]["full_name"] == "engineer_a"
        assert audit.details["after"]["full_name"] == "Инженер А"
    assert edit(admin, seed["engineer_a"], **{**body, "direction_ids": ["missing"]}).status_code == 422
    assert (
        edit(admin, seed["admin"], full_name="admin", role="senior", direction_ids=[seed["a"]]).status_code
        == 422
    )


def test_open_work_blocks_breaking_changes(login, seed):
    admin, senior = login("admin"), login("senior_a")
    task = create(senior, seed["a"])
    senior.post(
        f"/api/tasks/{task['id']}/assign",
        json={"version": 1, "assignee_id": seed["lab"], "reviewer_id": seed["engineer_a"]},
    )
    moved = edit(
        admin, seed["engineer_a"], full_name="engineer_a", role="engineer", direction_ids=[seed["b"]]
    )
    assert moved.status_code == 409 and "проверяющим" in moved.json()["detail"]
    demoted = edit(admin, seed["engineer_a"], full_name="engineer_a", role="lab", direction_ids=[seed["a"]])
    assert demoted.status_code == 409 and "новая роль" in demoted.json()["detail"]
    with SessionLocal() as db:
        db.get(Task, task["id"]).status = "completed"
        db.commit()
    assert (
        edit(
            admin, seed["engineer_a"], full_name="engineer_a", role="engineer", direction_ids=[seed["b"]]
        ).status_code
        == 200
    )


def test_routing_rules_keep_their_senior(login, seed):
    admin = login("admin")
    with SessionLocal() as db:
        db.add(
            RoutingRule(
                service="АСУ",
                direction_id=seed["b"],
                responsible_senior_id=seed["senior_b"],
                created_by=seed["admin"],
            )
        )
        db.commit()
    demote = edit(admin, seed["senior_b"], full_name="senior_b", role="engineer", direction_ids=[seed["b"]])
    assert demote.status_code == 409 and "правилах" in demote.json()["detail"]
    move = edit(admin, seed["senior_b"], full_name="senior_b", role="senior", direction_ids=[seed["a"]])
    assert move.status_code == 409 and "правилах" in move.json()["detail"]
    both = edit(
        admin, seed["senior_b"], full_name="senior_b", role="senior", direction_ids=[seed["a"], seed["b"]]
    )
    assert both.status_code == 200


def test_admin_password_reset_revokes_sessions(login, seed):
    admin, engineer = login("admin"), login("engineer_a")
    assert admin.post(f"/api/users/{seed['admin']}/password", json={"password": "x" * 12}).status_code == 422
    assert (
        login("senior_a")
        .post(f"/api/users/{seed['engineer_a']}/password", json={"password": "y" * 12})
        .status_code
        == 403
    )
    new = "new-engineer-password-2026"
    assert admin.post(f"/api/users/{seed['engineer_a']}/password", json={"password": new}).status_code == 200
    assert engineer.get("/api/auth/me").status_code == 401
    with TestClient(app) as client:
        client.headers["Origin"] = "http://testserver"
        old = client.post("/api/auth/login", json={"username": "engineer_a", "password": PASSWORD})
        assert old.status_code == 401
        assert (
            client.post("/api/auth/login", json={"username": "engineer_a", "password": new}).status_code
            == 200
        )


def test_own_password_change_keeps_current_session_only(login, seed):
    current, other = login("engineer_a"), login("engineer_a")
    wrong = current.post("/api/auth/password", json={"current_password": "nope", "new_password": "z" * 12})
    assert wrong.status_code == 422
    short = current.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": "short"})
    assert short.status_code == 422
    changed = current.post(
        "/api/auth/password", json={"current_password": PASSWORD, "new_password": "  spaces kept 2026  "}
    )
    assert changed.status_code == 200
    assert current.get("/api/auth/me").status_code == 200
    assert other.get("/api/auth/me").status_code == 401
    with TestClient(app) as client:
        client.headers["Origin"] = "http://testserver"
        body = {"username": "engineer_a", "password": "  spaces kept 2026  "}
        assert client.post("/api/auth/login", json=body).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(AuditEvent.action).where(AuditEvent.action == "password_changed"))

"""Release regressions: access changes, readiness and backup integrity."""

import pytest
from conftest import create
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select, text
from test_documents import upload
from test_duty import shift

from app import documents, operations
from app.config import Settings, settings
from app.db import SessionLocal
from app.main import app
from app.models import DocumentVersion, DutyShift


def edit(admin, seed, role="engineer", direction="a"):
    return admin.post(
        f"/api/users/{seed['engineer_a']}",
        json={
            "full_name": "Engineer",
            "role": role,
            "direction_ids": [seed[direction]],
        },
    )


def test_lab_role_requires_review_on_existing_work(login, seed):
    senior, admin = login("senior_a"), login("admin")
    task = create(senior, seed["a"])
    assigned = senior.post(
        f"/api/tasks/{task['id']}/assign",
        json={
            "version": task["version"],
            "assignee_id": seed["engineer_a"],
        },
    )
    assert assigned.status_code == 200
    assert edit(admin, seed, role="lab").status_code == 409
    reviewed = senior.post(
        f"/api/tasks/{task['id']}/assign",
        json={
            "version": assigned.json()["version"],
            "assignee_id": seed["engineer_a"],
            "reviewer_id": seed["senior_a"],
        },
    )
    assert reviewed.status_code == 200
    assert edit(admin, seed, role="lab").status_code == 200


@pytest.mark.parametrize("change", [{"role": "lab"}, {"direction": "b"}])
def test_staff_changes_preserve_roster(login, seed, change):
    senior, admin = login("senior_a"), login("admin")
    scheduled = shift(senior, seed["a"], seed["engineer_a"], 1, 3)
    assert scheduled.status_code == 201
    assert edit(admin, seed, **change).status_code == 409
    # Completed/cancelled shifts are historical records and don't block changes.
    with SessionLocal() as db:
        db.get(DutyShift, scheduled.json()["id"]).status = "cancelled"
        db.commit()
    assert edit(admin, seed, **change).status_code == 200


def test_pending_handover_preserves_recipient_membership(login, seed):
    senior, admin = login("senior_a"), login("admin")
    scheduled = shift(senior, seed["a"], seed["senior_a"], 1, 3).json()
    handover = senior.post(
        f"/api/duty/shifts/{scheduled['id']}/handover",
        json={
            "to_user_id": seed["engineer_a"],
            "reason": "Замена",
        },
    )
    assert handover.status_code == 201
    assert edit(admin, seed, direction="b").status_code == 409


@pytest.mark.parametrize("place", ["assignee_id", "reviewer_id"])
def test_staff_changes_preserve_active_plans_and_validate_resume(login, seed, place):
    senior, admin = login("senior_a"), login("admin")
    asset = senior.post(
        "/api/assets",
        json={
            "name": "Test",
            "kind": "system",
            "direction_id": seed["a"],
        },
    ).json()
    response = senior.post(
        "/api/maintenance/plans",
        json={
            "title": "Test",
            "asset_id": asset["id"],
            "direction_id": seed["a"],
            "frequency": "daily",
            "start_time": "08:00",
            "starts_on": "2027-03-01",
            "due_hours": 8,
            "responsible_senior_id": seed["senior_a"],
            "assignee_mode": "fixed" if place == "assignee_id" else "senior",
            place: seed["engineer_a"],
        },
    )
    assert response.status_code == 201, response.text
    assert edit(admin, seed, role="lab").status_code == 409
    assert edit(admin, seed, direction="b").status_code == 409
    plan = response.json()
    paused = senior.post(
        f"/api/maintenance/plans/{plan['id']}/pause",
        json={
            "paused": True,
        },
    )
    assert paused.status_code == 200
    assert edit(admin, seed, direction="b").status_code == 200
    resumed = senior.post(
        f"/api/maintenance/plans/{plan['id']}/pause",
        json={
            "paused": False,
        },
    )
    assert resumed.status_code == 422


def test_invalid_inputs_do_not_echo_passwords_or_crash_csrf(login):
    admin = login("admin")
    secret = "secret-value-sentinel"
    result = admin.post("/api/auth/password", json={"current_password": secret, "new_password": [secret]})
    assert result.status_code == 422 and secret not in result.text
    assert admin.post("/api/auth/logout", headers={"x-csrf-token": b"\xff"}).status_code == 403


def test_readiness_checks_migration_and_storage(seed, tmp_path, monkeypatch):
    with TestClient(app) as client, SessionLocal() as db:
        assert client.get("/api/ready").status_code == 200
        previous = db.scalars(text("SELECT version_num FROM alembic_version")).all()
        try:
            db.execute(text("UPDATE alembic_version SET version_num = 'outdated'"))
            db.commit()
            assert client.get("/api/ready").status_code == 503
        finally:
            db.execute(text("DELETE FROM alembic_version"))
            for version in previous:
                db.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": version})
            db.commit()
        blocked = tmp_path / "not-a-directory"
        blocked.write_bytes(b"blocked")
        monkeypatch.setattr(settings(), "files_dir", str(blocked))
        assert client.get("/api/ready").status_code == 503
        assert client.get("/api/health").status_code == 200


def test_backup_verifier_detects_missing_and_corrupt_files(login):
    assert upload(login("admin")).status_code == 201
    with SessionLocal() as db:
        assert operations.verify_files(db) == {"checked": 1, "failed": 0}
        version = db.scalar(select(DocumentVersion))
        path = documents.file_path(version)
        original = path.read_bytes()
        path.write_bytes(b"x" * len(original))
        assert operations.verify_files(db)["failed"] == 1
        path.unlink()
        assert operations.verify_files(db)["failed"] == 1


@pytest.mark.parametrize(
    "origin,secure",
    [("http://ets.example", True), ("https://ets.example", False), ("https://ets.example/path", True)],
)
def test_production_requires_https_and_secure_cookies(origin, secure):
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="unused",
            app_env="production",
            public_origin=origin,
            cookie_secure=secure,
        )
    assert Settings(
        _env_file=None,
        database_url="unused",
        app_env="production",
        public_origin="https://ets.example",
        cookie_secure=True,
    )


@pytest.mark.parametrize("action", ["role", "active"])
def test_concurrent_admin_changes_preserve_an_active_administrator(login, seed, monkeypatch, action):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app import staff
    from app.models import User
    from app.security import passwords

    with SessionLocal() as db:
        other = User(
            username="other_admin",
            full_name="Other",
            role="admin",
            password_hash=passwords.hash("test-only-password-2026"),
        )
        db.add(other)
        db.commit()
        other_id = other.id
    first, second = login("admin"), login("other_admin")
    original = staff.lock_admin_access
    barrier = Barrier(2)

    def synchronized(db, actor_id):
        barrier.wait(timeout=10)
        original(db, actor_id)

    monkeypatch.setattr(staff, "lock_admin_access", synchronized)

    def change(client, target):
        if action == "active":
            return client.post(f"/api/users/{target}/active", json={"active": False}).status_code
        return client.post(
            f"/api/users/{target}",
            json={
                "full_name": "Engineer",
                "role": "engineer",
                "direction_ids": [seed["a"]],
            },
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(change, first, other_id), pool.submit(change, second, seed["admin"])]
        assert sorted(f.result(timeout=15) for f in futures) == [200, 403]
    with SessionLocal() as db:
        assert len(db.scalars(select(User).where(User.role == "admin", User.active.is_(True))).all()) == 1

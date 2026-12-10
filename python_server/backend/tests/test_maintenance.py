"""Planned maintenance: plan rules, idempotent generation, missed periods, checklists."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app import maintenance
from app.db import SessionLocal
from app.models import (
    ChecklistInstance,
    DutyShift,
    MaintenancePlan,
    MaintenanceRun,
    Task,
    TaskEvent,
    User,
    now,
)

ZONE = ZoneInfo("Asia/Qyzylorda")


def at(day, hour=9, minute=0):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=ZONE)


@pytest.fixture
def setup(login, seed):
    senior = login("senior_a")
    asset = senior.post(
        "/api/assets", json={"name": "Вентустановка", "kind": "system", "direction_id": seed["a"]}
    )
    template = senior.post(
        "/api/checklists",
        json={
            "name": "ТО вентиляции",
            "direction_id": seed["a"],
            "items": [{"text": "Проверить фильтры"}, {"text": "Сделать фото", "required": False}],
        },
    )
    return {"senior": senior, "asset": asset.json()["id"], "template": template.json()["id"], **seed}


def plan(setup, **overrides):
    body = {
        "title": "Вентиляция лаборатории",
        "asset_id": setup["asset"],
        "direction_id": setup["a"],
        "frequency": "daily",
        "start_time": "08:00",
        "starts_on": "2027-03-01",
        "due_hours": 8,
        "responsible_senior_id": setup["senior_a"],
        "template_id": setup["template"],
        **overrides,
    }
    return setup["senior"].post("/api/maintenance/plans", json=body)


def runs(plan_id):
    with SessionLocal() as db:
        return [
            (r.period, r.status, r.task_id is not None)
            for r in db.scalars(
                select(MaintenanceRun)
                .where(MaintenanceRun.plan_id == plan_id)
                .order_by(MaintenanceRun.period)
            )
        ]


def tasks(plan_id=None):
    with SessionLocal() as db:
        return db.scalars(select(Task).where(Task.kind == "maintenance").order_by(Task.id)).all()


def test_plan_rules(login, setup):
    a, b = setup["a"], setup["b"]
    assert login("engineer_a").post("/api/maintenance/plans", json={}).status_code == 422
    body = {
        "title": "План",
        "asset_id": setup["asset"],
        "direction_id": a,
        "frequency": "daily",
        "start_time": "08:00",
        "starts_on": "2027-03-01",
        "responsible_senior_id": setup["senior_a"],
    }
    assert login("engineer_a").post("/api/maintenance/plans", json=body).status_code == 403
    assert plan(setup, frequency="weekly").status_code == 422
    assert plan(setup, frequency="monthly").status_code == 422
    assert plan(setup, weekday=2).status_code == 422, "daily plans take no weekday"
    assert plan(setup, start_time="25:00").status_code == 422
    assert plan(setup, assignee_mode="fixed").status_code == 422
    assert (
        plan(
            setup, assignee_mode="fixed", assignee_id=setup["engineer_a"], reviewer_id=setup["engineer_a"]
        ).status_code
        == 422
    )
    assert plan(setup, assignee_mode="fixed", assignee_id=setup["lab"]).status_code == 422
    assert plan(setup, direction_id=b, responsible_senior_id=setup["senior_b"]).status_code == 403
    created = plan(setup, frequency="monthly", month_day=31)
    assert created.status_code == 201, created.text
    assert created.json()["schedule"] == "ежемесячно, 31-го (или последний день) в 08:00"


def test_generation_is_idempotent_and_snapshots_the_checklist(setup):
    plan_id = plan(setup).json()["id"]
    day = date(2027, 3, 1)
    assert maintenance.generate_due(at(day, 7, 59)) == 0, "the period has not started yet"
    assert maintenance.generate_due(at(day, 9)) == 1
    assert maintenance.generate_due(at(day, 9)) == 0
    assert maintenance.generate_due(at(day, 23)) == 0
    # Even if the progress marker were lost, the unique (plan, period) row prevents a duplicate.
    with SessionLocal() as db:
        db.get(MaintenancePlan, plan_id).last_period = None
        db.commit()
    assert maintenance.generate_due(at(day, 23)) == 0
    [task] = tasks()
    assert task.title == "ТО: Вентиляция лаборатории · 01.03.2027"
    assert (task.kind, task.status, task.assignee_id) == ("maintenance", "new", None)
    assert task.due_at == at(day, 16).astimezone(task.due_at.tzinfo)
    with SessionLocal() as db:
        checklist = db.scalar(select(ChecklistInstance).where(ChecklistInstance.task_id == task.id))
        assert [i["text"] for i in checklist.items] == ["Проверить фильтры", "Сделать фото"]
    assert maintenance.generate_due(at(day + timedelta(days=1), 8, 30)) == 1
    assert runs(plan_id) == [(day, "created", True), (day + timedelta(days=1), "created", True)]


@pytest.mark.parametrize("policy, created", [("latest", 1), ("all", 6)])
def test_missed_periods_follow_the_plan_policy(setup, policy, created):
    plan_id = plan(setup, missed_policy=policy).json()["id"]
    assert maintenance.generate_due(at(date(2027, 3, 6))) == created
    history = runs(plan_id)
    assert len(history) == 6 and history[-1][1] == "created"
    if policy == "latest":
        assert [status for _, status, _ in history[:-1]] == ["skipped"] * 5


def test_month_end_and_weekly_rules(setup):
    monthly = plan(
        setup, frequency="monthly", month_day=31, starts_on="2027-02-01", missed_policy="all"
    ).json()["id"]
    weekly = plan(setup, frequency="weekly", weekday=2, starts_on="2027-03-01", missed_policy="all").json()[
        "id"
    ]
    maintenance.generate_due(at(date(2027, 5, 1)))
    assert [p for p, _, _ in runs(monthly)] == [date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30)]
    assert all(p.weekday() == 2 for p, _, _ in runs(weekly)) and len(runs(weekly)) == 9


def test_decommissioned_asset_skips_the_period(setup):
    plan_id = plan(setup).json()["id"]
    senior = setup["senior"]
    asset = senior.get(f"/api/assets/{setup['asset']}").json()
    body = {
        "name": asset["name"],
        "kind": asset["kind"],
        "direction_id": setup["a"],
        "status": "decommissioned",
    }
    senior.post(f"/api/assets/{setup['asset']}", json={**body, "version": asset["version"]})
    maintenance.generate_due(at(date(2027, 3, 1)))
    assert runs(plan_id) == [(date(2027, 3, 1), "skipped", False)]
    with SessionLocal() as db:
        assert db.scalar(select(MaintenanceRun.reason)) == "Объект списан"


def test_paused_plan_is_not_caught_up_after_resume(setup):
    today = now().astimezone(ZONE).date()
    plan_id = plan(
        setup, start_time="00:00", starts_on=(today - timedelta(days=5)).isoformat(), missed_policy="all"
    ).json()["id"]
    senior = setup["senior"]
    assert (
        senior.post(f"/api/maintenance/plans/{plan_id}/pause", json={"paused": True}).json()["paused"] is True
    )
    assert maintenance.generate_due() == 0
    senior.post(f"/api/maintenance/plans/{plan_id}/pause", json={"paused": False})
    assert maintenance.generate_due() == 1
    assert runs(plan_id) == [(today, "created", True)]


def test_assignee_modes_and_unavailable_people(setup):
    fixed = plan(setup, assignee_mode="fixed", assignee_id=setup["engineer_a"]).json()["id"]
    duty = plan(setup, title="По дежурству", assignee_mode="on_duty").json()["id"]
    day = date(2027, 3, 1)
    with SessionLocal() as db:
        db.add(
            DutyShift(
                direction_id=setup["a"],
                user_id=setup["senior_a"],
                starts_at=at(day, 7),
                ends_at=at(day, 19),
                created_by=setup["senior_a"],
            )
        )
        db.commit()
    maintenance.generate_due(at(day))
    by_plan = {t.title.split(" · ")[0]: t for t in tasks()}
    assert by_plan["ТО: Вентиляция лаборатории"].assignee_id == setup["engineer_a"]
    assert by_plan["ТО: По дежурству"].assignee_id == setup["senior_a"]
    with SessionLocal() as db:
        db.get(User, setup["engineer_a"]).active = False
        db.commit()
    maintenance.generate_due(at(day + timedelta(days=1)))
    latest = {t.title.split(" · ")[0]: t for t in tasks() if t.title.endswith("02.03.2027")}
    assert latest["ТО: Вентиляция лаборатории"].assignee_id is None
    assert latest["ТО: По дежурству"].assignee_id is None, "no shift covers the second morning"
    with SessionLocal() as db:
        notes = [
            e.details["note"]
            for e in db.scalars(select(TaskEvent).where(TaskEvent.action == "maintenance_created"))
        ]
    assert "Исполнитель плана недоступен; исполнителя назначит старший" in notes
    assert fixed and duty


def test_checklist_is_filled_by_the_assignee_and_blocks_hand_in(login, setup):
    plan(setup, assignee_mode="fixed", assignee_id=setup["engineer_a"])
    maintenance.generate_due(at(date(2027, 3, 1)))
    [task] = tasks()
    setup["senior"].post(
        f"/api/checklists/{setup['template']}/versions", json={"items": [{"text": "Новый пункт шаблона"}]}
    )
    engineer = login("engineer_a")
    card = engineer.get(f"/api/tasks/{task.id}").json()
    assert [i["text"] for i in card["checklist"]["items"]] == ["Проверить фильтры", "Сделать фото"]
    assert card["checklist"]["can_edit"] is True
    progress = engineer.post(
        f"/api/tasks/{task.id}/status", json={"version": card["version"], "status": "in_progress"}
    )
    version = progress.json()["version"]
    blocked = engineer.post(
        f"/api/tasks/{task.id}/status", json={"version": version, "status": "completed", "note": "Готово"}
    )
    assert blocked.status_code == 422 and "осталось: 1" in blocked.json()["detail"]
    results = [{"done": True, "note": "Фильтры заменены"}, {"done": False}]
    checklist = card["checklist"]
    assert (
        setup["senior"]
        .post(f"/api/tasks/{task.id}/checklist", json={"version": checklist["version"], "results": results})
        .status_code
        == 403
    )
    assert (
        engineer.post(
            f"/api/tasks/{task.id}/checklist", json={"version": checklist["version"], "results": results[:1]}
        ).status_code
        == 422
    )
    saved = engineer.post(
        f"/api/tasks/{task.id}/checklist", json={"version": checklist["version"], "results": results}
    )
    assert saved.status_code == 200
    assert (
        engineer.post(
            f"/api/tasks/{task.id}/checklist", json={"version": checklist["version"], "results": results}
        ).status_code
        == 409
    )
    done = engineer.post(
        f"/api/tasks/{task.id}/status", json={"version": version, "status": "completed", "note": "Готово"}
    )
    assert done.status_code == 200, done.text


def test_one_broken_plan_does_not_stop_the_others(setup):
    good = plan(setup).json()["id"]
    broken = plan(setup, title="Сломанный").json()["id"]
    with SessionLocal() as db:
        db.get(MaintenancePlan, broken).start_time = "xx:yy"
        db.commit()
    assert maintenance.generate_due(at(date(2027, 3, 1))) == 1
    assert runs(good) == [(date(2027, 3, 1), "created", True)] and runs(broken) == []

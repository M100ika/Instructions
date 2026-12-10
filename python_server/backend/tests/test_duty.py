"""Duty shifts: permissions, overlaps, current duty, gaps, check-in and handover."""

import threading
import time
from datetime import timedelta

from sqlalchemy import select

from app import duty
from app.db import SessionLocal
from app.models import DutyEvent, DutyShift, now


def at(hours):
    """Local wall-clock time of the duty zone, `hours` from now, as the API expects it."""
    return (now() + timedelta(hours=hours)).astimezone(duty.zone()).strftime("%Y-%m-%dT%H:%M")


def shift(client, direction, user, start, end, kind="primary"):
    body = {
        "direction_id": direction,
        "user_id": user,
        "kind": kind,
        "starts_local": at(start),
        "ends_local": at(end),
    }
    return client.post("/api/duty/shifts", json=body)


def events(direction_id):
    with SessionLocal() as db:
        return [
            e.action
            for e in db.scalars(
                select(DutyEvent).where(DutyEvent.direction_id == direction_id).order_by(DutyEvent.id)
            )
        ]


def test_schedule_is_managed_by_the_directions_senior(login, seed):
    a = login("senior_a")
    assert shift(login("senior_b"), seed["a"], seed["engineer_a"], 1, 9).status_code == 403
    assert shift(login("engineer_a"), seed["a"], seed["engineer_a"], 1, 9).status_code == 403
    assert shift(a, seed["a"], seed["engineer_b"], 1, 9).status_code == 422
    assert shift(a, seed["a"], seed["lab"], 1, 9).status_code == 422
    assert shift(a, seed["a"], seed["engineer_a"], 9, 1).status_code == 422
    assert shift(a, seed["a"], seed["engineer_a"], 1, 80).status_code == 422
    assert shift(a, seed["a"], seed["engineer_a"], -9, -1).status_code == 422
    body = {
        "direction_id": seed["a"],
        "user_id": seed["engineer_a"],
        "starts_local": "2030-01-01T09:00+05:00",
        "ends_local": "2030-01-01T18:00",
    }
    assert a.post("/api/duty/shifts", json=body).status_code == 422
    created = shift(a, seed["a"], seed["engineer_a"], 1, 9)
    assert created.status_code == 201, created.text
    # Local 2030-01-01 09:00 in Asia/Qyzylorda (UTC+5) is stored as 04:00 UTC.
    fixed = a.post(
        "/api/duty/shifts",
        json={**body, "starts_local": "2030-01-01T09:00", "user_id": seed["senior_a"]},
    ).json()
    assert fixed["starts_at"].startswith("2030-01-01T04:00")
    assert events(seed["a"]) == ["shift_created", "shift_created"]


def test_overlaps_are_rejected_within_a_direction(login, seed):
    a, b = login("senior_a"), login("senior_b")
    assert shift(a, seed["a"], seed["engineer_a"], 10, 18).status_code == 201
    overlap = shift(a, seed["a"], seed["senior_a"], 16, 20)
    assert overlap.status_code == 409 and "Пересечение" in overlap.json()["detail"]
    assert shift(a, seed["a"], seed["senior_a"], 18, 20).status_code == 201, "touching shifts are fine"
    # The same person cannot be primary and backup at once.
    assert shift(a, seed["a"], seed["senior_a"], 17, 19, kind="backup").status_code == 409
    assert shift(a, seed["a"], seed["engineer_a"], 1, 12, kind="backup").status_code == 409
    assert shift(a, seed["a"], seed["senior_a"], 10, 16, kind="backup").status_code == 201
    assert shift(b, seed["b"], seed["engineer_b"], 10, 18).status_code == 201, "other direction"


def test_concurrent_writes_cannot_both_win(login, seed, monkeypatch):
    clients = [login("senior_a"), login("senior_a")]
    checked = duty.check_free

    def slow_check(*args, **kwargs):
        checked(*args, **kwargs)
        # Widen the race window between the overlap check and the insert.
        time.sleep(0.3)

    monkeypatch.setattr(duty, "check_free", slow_check)
    barrier, results = threading.Barrier(2), []

    def create(client, user):
        barrier.wait()
        results.append(shift(client, seed["a"], user, 2, 10).status_code)

    threads = [
        threading.Thread(target=create, args=(clients[0], seed["engineer_a"])),
        threading.Thread(target=create, args=(clients[1], seed["senior_a"])),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == [201, 409]


def test_overview_shows_current_duty_gaps_and_respects_visibility(login, seed):
    a, b = login("senior_a"), login("senior_b")
    shift(a, seed["a"], seed["engineer_a"], -1, 3)
    shift(a, seed["a"], seed["senior_a"], 5, 9)
    shift(a, seed["a"], seed["senior_a"], -1, 1, kind="backup")
    shift(b, seed["b"], seed["engineer_b"], 1, 4)
    view = login("engineer_a").get("/api/duty", params={"days": 2}).json()
    assert view["timezone"] == "Asia/Qyzylorda"
    [direction] = view["directions"]
    assert direction["id"] == seed["a"] and direction["can_manage"] is False
    assert direction["now"]["primary"]["user_id"] == seed["engineer_a"]
    assert direction["now"]["backup"]["user_id"] == seed["senior_a"]
    # Colleagues eligible for duty: names for the schedule, no lab staff or administrators.
    assert {m["id"] for m in direction["members"]} == {seed["engineer_a"], seed["senior_a"]}
    assert view["people"][seed["senior_a"]] == "senior_a"
    [gap] = direction["gaps"]
    assert gap["starts_at"] < gap["ends_at"]
    senior_view = a.get("/api/duty", params={"days": 2}).json()
    assert {d["id"] for d in senior_view["directions"]} == {seed["a"], seed["b"]}
    b_view = next(d for d in senior_view["directions"] if d["id"] == seed["b"])
    assert b_view["now"]["primary"] is None and b_view["can_manage"] is False


def test_check_in_only_on_own_running_shift(login, seed):
    a, engineer = login("senior_a"), login("engineer_a")
    current = shift(a, seed["a"], seed["engineer_a"], -1, 3).json()
    future = shift(a, seed["a"], seed["engineer_a"], 5, 9).json()
    assert current["capabilities"]["check_in"] is False, "the manager does not check in for others"
    assert a.post(f"/api/duty/shifts/{current['id']}/check-in").status_code == 403
    first = engineer.post(f"/api/duty/shifts/{current['id']}/check-in")
    assert first.status_code == 200 and first.json()["checked_in_at"]
    assert (
        engineer.post(f"/api/duty/shifts/{current['id']}/check-in").json()["checked_in_at"]
        == first.json()["checked_in_at"]
    )
    assert engineer.post(f"/api/duty/shifts/{future['id']}/check-in").status_code == 409
    assert login("engineer_b").post(f"/api/duty/shifts/{current['id']}/check-in").status_code == 404


def test_handover_takes_effect_only_after_acceptance(login, seed):
    a, engineer = login("senior_a"), login("engineer_a")
    current = shift(a, seed["a"], seed["engineer_a"], -1, 3).json()
    body = {"to_user_id": seed["senior_a"], "reason": "Заболел"}
    handover = engineer.post(f"/api/duty/shifts/{current['id']}/handover", json=body)
    assert handover.status_code == 201, handover.text
    assert engineer.post(f"/api/duty/shifts/{current['id']}/handover", json=body).status_code == 409
    view = a.get("/api/duty").json()["directions"]
    assert next(d for d in view if d["id"] == seed["a"])["now"]["primary"]["user_id"] == seed["engineer_a"]
    pending = engineer.get("/api/duty").json()["handovers"]
    assert pending[0]["to_user_id"] == seed["senior_a"] and pending[0]["can_accept"] is False
    handover_id = handover.json()["id"]
    assert engineer.post(f"/api/duty/handovers/{handover_id}/accept").status_code == 403
    accepted = a.post(f"/api/duty/handovers/{handover_id}/accept")
    assert accepted.status_code == 200 and accepted.json()["status"] == "accepted"
    assert a.post(f"/api/duty/handovers/{handover_id}/accept").status_code == 409
    view = a.get("/api/duty").json()["directions"]
    assert next(d for d in view if d["id"] == seed["a"])["now"]["primary"]["user_id"] == seed["senior_a"]
    with SessionLocal() as db:
        shifts = db.scalars(select(DutyShift).order_by(DutyShift.id)).all()
        # The past part stays with the engineer; the rest belongs to the replacement.
        assert [(s.user_id, s.status) for s in shifts] == [
            (seed["engineer_a"], "scheduled"),
            (seed["senior_a"], "scheduled"),
        ]
        assert shifts[0].ends_at == shifts[1].starts_at <= now()
    assert events(seed["a"])[-2:] == ["handover_requested", "handover_accepted"]


def test_declined_and_superseded_handovers(login, seed):
    a, engineer = login("senior_a"), login("engineer_a")
    future = shift(a, seed["a"], seed["engineer_a"], 5, 9).json()
    body = {"to_user_id": seed["senior_a"], "reason": "Отпуск"}
    first = engineer.post(f"/api/duty/shifts/{future['id']}/handover", json=body).json()["id"]
    assert a.post(f"/api/duty/handovers/{first}/decline").json()["status"] == "declined"
    second = engineer.post(f"/api/duty/shifts/{future['id']}/handover", json=body).json()["id"]
    assert engineer.post(f"/api/duty/shifts/{future['id']}/force", json=body).status_code == 403
    assert a.post(f"/api/duty/shifts/{future['id']}/force", json={**body, "reason": ""}).status_code == 422
    forced = a.post(f"/api/duty/shifts/{future['id']}/force", json=body)
    assert forced.status_code == 200 and forced.json()["user_id"] == seed["senior_a"]
    assert forced.json()["id"] == future["id"], "a future shift changes hands as a whole"
    assert a.post(f"/api/duty/handovers/{second}/accept").status_code == 409
    assert events(seed["a"])[-2:] == ["handover_cancelled", "shift_forced"]


def test_cancel_future_and_end_running_shift(login, seed):
    a = login("senior_a")
    future = shift(a, seed["a"], seed["engineer_a"], 5, 9).json()
    current = shift(a, seed["a"], seed["senior_a"], -1, 3).json()
    stale = a.post(f"/api/duty/shifts/{future['id']}/cancel", json={"version": future["version"] + 1})
    assert stale.status_code == 409
    cancelled = a.post(f"/api/duty/shifts/{future['id']}/cancel", json={"version": future["version"]})
    assert cancelled.json()["status"] == "cancelled"
    no_reason = a.post(f"/api/duty/shifts/{current['id']}/cancel", json={"version": current["version"]})
    assert no_reason.status_code == 422
    ended = a.post(
        f"/api/duty/shifts/{current['id']}/cancel",
        json={"version": current["version"], "reason": "Вызов отменён"},
    ).json()
    assert ended["status"] == "scheduled" and ended["running"] is False
    assert events(seed["a"])[-2:] == ["shift_cancelled", "shift_ended_early"]

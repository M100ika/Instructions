"""Asset registry: management rights, uniqueness, hierarchy, visibility and task history."""


def asset(client, **body):
    return client.post("/api/assets", json={"kind": "equipment", **body})


def test_registry_is_managed_per_direction(login, seed):
    a, admin = login("senior_a"), login("admin")
    assert asset(login("senior_b"), name="Щит 1", direction_id=seed["a"]).status_code == 403
    assert asset(login("engineer_a"), name="Щит 1", direction_id=seed["a"]).status_code == 403
    assert asset(a, name="Корпус 7", kind="location").status_code == 403, "no direction: administrator only"
    assert asset(admin, name="Корпус 7", kind="location").status_code == 201
    created = asset(a, name="Щит 1", direction_id=seed["a"], inventory_number="INV-1")
    assert created.status_code == 201, created.text
    assert asset(a, name="Щит 2", direction_id=seed["a"], inventory_number="INV-1").status_code == 409
    assert asset(a, name="Щит 3", direction_id=seed["a"]).status_code == 201
    assert asset(a, name="Щит 4", direction_id=seed["a"]).status_code == 201, "empty inventory numbers repeat"
    bad = asset(a, name="Щит 5", direction_id=seed["a"], responsible_id=seed["engineer_b"])
    assert bad.status_code == 422 and "направлении" in bad.json()["detail"]
    good = asset(a, name="Щит 6", direction_id=seed["a"], responsible_id=seed["engineer_a"])
    assert good.status_code == 201


def test_hierarchy_cannot_loop(login, seed):
    admin = login("admin")
    building = asset(admin, name="Корпус", kind="location").json()
    lab = asset(admin, name="Лаборатория 1", kind="lab", parent_id=building["id"]).json()
    device = asset(admin, name="Анализатор", parent_id=lab["id"]).json()
    body = {"name": "Корпус", "kind": "location", "status": "active", "version": building["version"]}
    looped = admin.post(f"/api/assets/{building['id']}", json={**body, "parent_id": device["id"]})
    assert looped.status_code == 422 and "сам в себя" in looped.json()["detail"]
    itself = admin.post(f"/api/assets/{building['id']}", json={**body, "parent_id": building["id"]})
    assert itself.status_code == 422
    detail = admin.get(f"/api/assets/{lab['id']}").json()
    assert detail["parent_name"] == "Корпус" and [c["name"] for c in detail["children"]] == ["Анализатор"]


def test_visibility_and_task_history(login, seed):
    a, admin = login("senior_a"), login("admin")
    mine = asset(a, name="Щит А", direction_id=seed["a"]).json()
    shared = asset(admin, name="Общий корпус", kind="location").json()
    other = asset(login("senior_b"), name="Щит Б", direction_id=seed["b"]).json()
    engineer_b = login("engineer_b")
    names = {i["name"] for i in engineer_b.get("/api/assets").json()["items"]}
    assert names == {"Общий корпус", "Щит Б"}
    assert engineer_b.get(f"/api/assets/{mine['id']}").status_code == 404
    assert shared

    def task(asset_id):
        return a.post(
            "/api/tasks", json={"title": "Ремонт щита", "direction_id": seed["a"], "asset_id": asset_id}
        )

    assert task(other["id"]).status_code == 422
    created = task(mine["id"])
    assert created.status_code == 201 and created.json()["asset_id"] == mine["id"]
    card = a.get(f"/api/tasks/{created.json()['id']}").json()
    assert card["asset"] == {"id": mine["id"], "name": "Щит А", "status": "active"}
    history = a.get(f"/api/assets/{mine['id']}").json()["tasks"]
    assert [t["id"] for t in history] == [created.json()["id"]]
    # Engineers see only the history entries they may see as tasks.
    assert login("engineer_a").get(f"/api/assets/{mine['id']}").json()["tasks"] == []


def test_decommissioning_keeps_history_and_blocks_new_tasks(login, seed):
    a = login("senior_a")
    item = asset(a, name="Насос", direction_id=seed["a"]).json()
    body = {"name": "Насос", "kind": "equipment", "direction_id": seed["a"], "status": "decommissioned"}
    assert (
        a.post(f"/api/assets/{item['id']}", json={**body, "version": item["version"] + 1}).status_code == 409
    )
    done = a.post(f"/api/assets/{item['id']}", json={**body, "version": item["version"]})
    assert done.status_code == 200 and done.json()["status"] == "decommissioned"
    assert a.get("/api/assets").json()["total"] == 0
    assert a.get("/api/assets", params={"decommissioned": True}).json()["total"] == 1
    blocked = a.post(
        "/api/tasks", json={"title": "Ремонт насоса", "direction_id": seed["a"], "asset_id": item["id"]}
    )
    assert blocked.status_code == 422 and "списан" in blocked.json()["detail"]

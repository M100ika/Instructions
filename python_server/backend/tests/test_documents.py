"""Documents: upload limits and checks, scoped access, versions, downloads, archive."""

import os
from pathlib import Path
from urllib.parse import quote

from app import documents
from app.config import settings

PDF = b"%PDF-1.4\n% test document\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def upload(client, name="schema.pdf", body=PDF, **params):
    params = {"title": "Схема щита", "category": "schematic", **params}
    return client.post(
        "/api/documents",
        params=params,
        content=body,
        headers={"X-File-Name": quote(name), "Content-Type": "application/octet-stream"},
    )


def stored_files():
    root = Path(settings().files_dir)
    return sorted(p for p in root.rglob("*") if p.is_file())


def test_upload_rights_and_file_checks(login, seed, monkeypatch):
    a, admin = login("senior_a"), login("admin")
    before = stored_files()
    assert upload(login("engineer_a"), direction_id=seed["a"]).status_code == 403
    assert upload(login("senior_b"), direction_id=seed["a"]).status_code == 403
    assert upload(a).status_code == 403, "documents for everyone: administrator only"
    assert upload(a, name="virus.exe", direction_id=seed["a"]).status_code == 415
    assert upload(a, body=PNG, direction_id=seed["a"]).status_code == 415, "PDF name, PNG content"
    assert upload(a, body=b"", direction_id=seed["a"]).status_code == 422
    assert (
        upload(a, name="notes.txt", body="текст".encode("cp1251"), direction_id=seed["a"]).status_code == 415
    )
    monkeypatch.setattr(settings(), "files_max_mb", 1)
    big = upload(a, body=PDF + b"0" * (1024 * 1024), direction_id=seed["a"])
    assert big.status_code == 413
    monkeypatch.setattr(settings(), "files_max_mb", 25)
    # Refused uploads leave nothing behind, neither temporary nor final files.
    assert stored_files() == before
    created = upload(a, name="../../etc/Схема 1.pdf", direction_id=seed["a"])
    assert created.status_code == 201, created.text
    assert upload(admin, name="Регламент.pdf", category="regulation").status_code == 201
    detail = a.get(f"/api/documents/{created.json()['id']}").json()
    [version] = detail["versions"]
    assert version["filename"] == "Схема 1.pdf" and version["size"] == len(PDF)
    [path] = [p for p in stored_files() if p.name not in {f.name for f in before}][:1]
    assert path.is_relative_to(Path(settings().files_dir)) and "Схема" not in str(path)


def test_scoped_access_and_downloads(login, seed):
    a, admin = login("senior_a"), login("admin")
    own = upload(a, direction_id=seed["a"]).json()["id"]
    general = upload(admin, name="Общий.pdf", category="regulation").json()["id"]
    engineer_a, engineer_b = login("engineer_a"), login("engineer_b")
    assert {d["id"] for d in engineer_b.get("/api/documents").json()["items"]} == {general}
    assert engineer_b.get(f"/api/documents/{own}").status_code == 404
    version = engineer_a.get(f"/api/documents/{own}").json()["versions"][0]
    path = f"/api/documents/{own}/versions/{version['id']}/file"
    response = engineer_a.get(path)
    assert response.status_code == 200 and response.content == PDF
    assert response.headers["content-disposition"].startswith("attachment")
    assert response.headers["content-security-policy"] == "sandbox"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert engineer_b.get(path).status_code == 404
    assert engineer_a.get(f"/api/documents/{general}/versions/{version['id']}/file").status_code == 404


def test_asset_scope_versions_archive_and_lost_file(login, seed):
    b = login("senior_b")
    asset_id = b.post(
        "/api/assets", json={"name": "Насос", "kind": "equipment", "direction_id": seed["b"]}
    ).json()["id"]
    assert upload(login("senior_a"), asset_id=asset_id).status_code == 403
    document_id = upload(b, name="pump.pdf", asset_id=asset_id).json()["id"]
    assert upload(b, asset_id=asset_id, direction_id=seed["b"]).status_code == 422
    listed = login("engineer_b").get("/api/documents", params={"asset_id": asset_id}).json()["items"]
    assert [d["scope_direction_id"] for d in listed] == [seed["b"]]
    assert login("engineer_a").get(f"/api/documents/{document_id}").status_code == 404

    second = b.post(
        f"/api/documents/{document_id}/versions",
        params={"note": "Исправлена схема"},
        content=PNG,
        headers={"X-File-Name": "pump.png"},
    )
    assert second.status_code == 201
    detail = b.get(f"/api/documents/{document_id}").json()
    assert [v["number"] for v in detail["versions"]] == [2, 1]
    assert detail["latest"]["content_type"] == "image/png"
    first = detail["versions"][1]
    assert b.get(f"/api/documents/{document_id}/versions/{first['id']}/file").content == PDF

    assert (
        login("engineer_b").post(f"/api/documents/{document_id}/archive", json={"archived": True}).status_code
        == 403
    )
    assert b.post(f"/api/documents/{document_id}/archive", json={"archived": True}).json()["archived"] is True
    assert b.get("/api/documents").json()["total"] == 0
    assert b.get("/api/documents", params={"archived": True}).json()["total"] == 1
    refused = b.post(f"/api/documents/{document_id}/versions", content=PDF, headers={"X-File-Name": "x.pdf"})
    assert refused.status_code == 409

    with documents.SessionLocal() as db:
        version = db.get(documents.DocumentVersion, first["id"])
        os.remove(documents.file_path(version))
    lost = b.get(f"/api/documents/{document_id}/versions/{first['id']}/file")
    assert lost.status_code == 410 and "резервной копии" in lost.json()["detail"]

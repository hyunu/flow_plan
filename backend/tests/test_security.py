"""API 보안 Acceptance Criteria 테스트 (§48).

- 인증 없이 보호 API 호출 불가
- 만료된 Access Token으로 호출 불가
- 권한 없는 사용자의 Project ID 직접 입력 차단(IDOR/BOLA)
- 권한 없는 사용자가 타인 Task 수정 불가
- Project Member가 System Admin API 호출 불가
- Refresh Token 회전/폐기
- Rate Limit 적용
- Audit Log 기록
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed(db)
    db.close()


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    from app.core.ratelimit import _backend

    if hasattr(_backend, "reset"):
        _backend.reset()
    yield


@pytest.fixture()
def client():
    return TestClient(app)


def _login(client, username: str, password: str) -> dict:
    r = client.post("/auth/login", data={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture()
def admin(client):
    return _login(client, "admin", "admin123")


@pytest.fixture()
def pm(client):
    return _login(client, "pm_a", "pm123")


@pytest.fixture()
def member(client):
    return _login(client, "dev_back", "member123")


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------- §48-1: 인증 없이 보호 API 호출 불가 ----------
@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/projects"),
        ("POST", "/projects"),
        ("GET", "/tasks"),
        ("POST", "/tasks"),
        ("GET", "/challenges"),
        ("GET", "/audit"),
        ("GET", "/users"),
        ("POST", "/reports/daily/generate"),
    ],
)
def test_unauthenticated_blocked(client, method, path):
    r = client.request(method, path, json={} if method == "POST" else None)
    assert r.status_code in (401, 422), f"{method} {path} -> {r.status_code}"


# ---------- §48-2: 만료된 Access Token 차단 ----------
def test_expired_access_token_blocked(client):
    from jose import jwt as pyjwt
    from datetime import datetime, timezone

    from app.core.config import settings

    # 명시적으로 만료된 access token
    expired_payload = {
        "sub": "1", "type": "access",
        "exp": datetime.now(timezone.utc).timestamp() - 60,
    }
    expired = pyjwt.encode(expired_payload, settings.secret_key, algorithm=settings.algorithm)
    r = client.get("/projects", headers=_auth(expired))
    assert r.status_code == 401

    # refresh token은 access token으로 사용 불가해야 함
    from app.core.security import create_refresh_token

    refresh = create_refresh_token(SessionLocal(), 1)
    r = client.get("/projects", headers=_auth(refresh))
    assert r.status_code == 401


# ---------- §48-3: IDOR/BOLA - 다른 프로젝트 ID 직접 입력 차단 ----------
def test_idor_project_access_blocked(client, member, admin):
    # 멤버(dev_back)은 Project A(1)만 참여. 프로젝트 9999 존재하지 않음 -> 404
    r = client.get("/projects/9999", headers=_auth(member["access_token"]))
    assert r.status_code == 404

    # outsider 사용자 생성(SysAdmin 전용 API)
    r = client.post("/users", headers=_auth(admin["access_token"]), json={
        "username": "outsider", "email": "out@x.com", "name": "외부인", "password": "pass123", "role_id": 3,
    })
    assert r.status_code == 200, r.text
    r = client.post("/auth/login", data={"username": "outsider", "password": "pass123"})
    assert r.status_code == 200, r.text
    outsider = r.json()
    # outsider(member 아님)가 project 1 접근 -> 403
    r = client.get("/projects/1", headers=_auth(outsider["access_token"]))
    assert r.status_code == 403
    # outsider가 SysAdmin API 호출 -> 403
    r = client.post("/users", headers=_auth(outsider["access_token"]), json={
        "username": "u2", "email": "u2@x.com", "name": "u2", "password": "x", "role_id": 3,
    })
    assert r.status_code == 403


def test_idor_task_direct_id(client, member):
    # 멤버(dev_back)은 Project A 소속 -> task 1 조회 가능
    r = client.get("/tasks/1", headers=_auth(member["access_token"]))
    assert r.status_code in (200, 403)
    # 존재하지 않는 task -> 404
    r = client.get("/tasks/99999", headers=_auth(member["access_token"]))
    assert r.status_code == 404


# ---------- §48-4: 권한 없는 사용자가 타인 Task 수정 불가 ----------
def test_member_cannot_edit_task(client, member):
    # 멤버(dev_back)은 멤버(manage 불가). Task 수정(PUT)은 manage 권한 필요
    r = client.put("/tasks/1", headers=_auth(member["access_token"]), json={"title": "hacked"})
    assert r.status_code == 403


# ---------- §48-5: Member가 System Admin API 호출 불가 ----------
def test_member_cannot_call_admin_api(client, member):
    r = client.get("/users", headers=_auth(member["access_token"]))
    assert r.status_code == 403
    r = client.get("/audit", headers=_auth(member["access_token"]))
    assert r.status_code == 403


# ---------- Refresh Token 회전/폐기 ----------
def test_refresh_token_rotation_and_revocation(client, member):
    refresh = member["refresh_token"]
    # 정상 refresh
    r = client.post("/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 200
    new_pair = r.json()
    assert new_pair["access_token"] and new_pair["refresh_token"] != refresh
    # 재사용(이전 refresh) -> 401 (회전으로 폐기됨)
    r = client.post("/auth/refresh", json={"refresh_token": refresh})
    assert r.status_code == 401

    # logout 시 모든 refresh token 폐기
    r = client.post("/auth/logout", headers=_auth(new_pair["access_token"]))
    assert r.status_code == 200
    r = client.post("/auth/refresh", json={"refresh_token": new_pair["refresh_token"]})
    assert r.status_code == 401


def test_refresh_with_wrong_token(client):
    r = client.post("/auth/refresh", json={"refresh_token": "invalid-token"})
    assert r.status_code == 401


# ---------- Rate Limit ----------
def test_login_rate_limit(client):
    # login limit: 20회/5분
    r = None
    for _ in range(21):
        r = client.post("/auth/login", data={"username": "dev_back", "password": "wrong"})
    assert r.status_code == 429


# ---------- Audit Log ----------
def test_audit_log_created(client, admin):
    r = client.get("/audit", headers=_auth(admin["access_token"]))
    assert r.status_code == 200
    logs = r.json()
    assert len(logs) > 0
    # 로그인 성공/실패 기록 확인
    actions = {l["action"] for l in logs}
    assert "login" in actions
    assert any(l["entity"] == "Auth" for l in logs)  # 실패 기록 포함


def test_audit_log_not_exposed_to_member(client, member):
    r = client.get("/audit", headers=_auth(member["access_token"]))
    assert r.status_code == 403


def test_project_backup_restore(client, admin):
    h = _auth(admin["access_token"])
    listed = client.get("/projects", headers=h)
    assert listed.status_code == 200
    pid = listed.json()[0]["id"]
    bak = client.get(f"/projects/{pid}/backup", headers=h)
    assert bak.status_code == 200
    data = bak.json()
    assert data["kind"] == "flowplan.project"
    assert data["tasks"]
    data["project"]["name"] = "복원 테스트"
    r = client.post("/projects/restore", headers=h, json=data)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "복원 테스트"


def test_setup_blocked_when_users_exist(client):
    r = client.get("/auth/setup-status")
    assert r.status_code == 200
    assert r.json()["needs_setup"] is False
    r = client.post("/auth/setup", json={"username": "hacker", "password": "password1", "name": "x"})
    assert r.status_code == 409

# ---------- CORS: 로컬 개발·데스크톱만 기본 허용, 외부 도메인 차단 ----------
def test_cors_allows_local_dev_origin(client):
    r = client.get("/health", headers={"Origin": "http://localhost:5174"})
    assert r.status_code == 200
    assert r.headers.get("access-control-allow-origin") in ("http://localhost:5174", "*")


def test_cors_allows_desktop_webview_origin(client):
    # 데스크톱 앱은 127.0.0.1의 임의 포트에서 UI를 서빙한다.
    r = client.get("/health", headers={"Origin": "http://127.0.0.1:53123"})
    assert r.headers.get("access-control-allow-origin") in ("http://127.0.0.1:53123", "*")


def test_cors_blocks_unknown_origin(client):
    r = client.get("/health", headers={"Origin": "https://evil.example"})
    assert r.status_code == 200
    assert "access-control-allow-origin" not in r.headers


# ---------- 구조화 로깅 ----------
def test_request_log_written_as_json(client, caplog):
    import json
    import logging

    with caplog.at_level(logging.INFO, logger="flow_plan.request"):
        r = client.get("/health")
    assert r.status_code == 200
    rec = next((x for x in caplog.records if x.name == "flow_plan.request"), None)
    assert rec is not None, "요청 로그가 남지 않았다"
    data = json.loads(rec.getMessage())
    assert data["event"] == "request"
    assert data["path"] == "/health"
    assert data["status"] == 200
    assert data["duration_ms"] >= 0


def test_delete_project_is_soft_delete_and_hidden(client, admin):
    """프로젝트 삭제는 soft delete: 데이터 보존, 조회·챌린지·오늘 리포트에서는 제외된다."""
    from datetime import date

    h = _auth(admin["access_token"])
    r = client.post("/projects", headers=h, json={"name": "삭제 대상 프로젝트(soft)"})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    # 과거 계획일 → 지연 태스크가 되어 챌린지가 생성된다
    a = client.post("/tasks", headers=h, json={"project_id": pid, "title": "A",
        "plan_start": "2026-11-02", "plan_end": "2026-11-06", "workload": 40}).json()["id"]
    b = client.post("/tasks", headers=h, json={"project_id": pid, "title": "B",
        "plan_start": "2026-11-09", "plan_end": "2026-11-10", "workload": 24}).json()["id"]
    client.post("/dependencies", headers=h, json={"predecessor_id": a, "successor_id": b, "dependency_type": "FS"})
    client.post(f"/tasks/{a}/assignments", headers=h, json={"user_id": 1, "workload_hours": 40})
    client.put(f"/tasks/{a}", headers=h, json={"plan_end": "2026-11-05", "change_reason": "삭제 테스트"})
    client.post("/challenges/generate", headers=h)
    client.post(f"/reports/weekly/generate/{pid}", headers=h)
    client.get(f"/dashboard/projects/{pid}", headers=h)
    client.post(f"/projects/{pid}/presence", headers=h, json={"task_id": a})
    client.post("/reports/daily/generate", headers=h)

    from app.core.database import SessionLocal
    from app.models.entities import (
        AuditLog, Challenge, DailyReport, Milestone, Project, ProjectMember, ScheduleChange, Task, WeeklyReport,
    )

    db = SessionLocal()
    try:
        db.add(Milestone(project_id=pid, name="오픈"))
        db.commit()
        rep = db.query(DailyReport).filter_by(user_id=1, report_date=date.today()).first()
        assert "삭제 대상 프로젝트(soft)" in rep.content
        assert db.query(Challenge).filter_by(project_id=pid).count() >= 1
    finally:
        db.close()

    r = client.delete(f"/projects/{pid}", headers=h)
    assert r.status_code == 200 and r.json()["message"] == "deleted"
    assert client.get(f"/projects/{pid}", headers=h).status_code == 404
    listed = [p["id"] for p in client.get("/projects", headers=h).json()]
    assert pid not in listed
    chs = client.post("/challenges/generate", headers=h).json()
    assert all(c.get("project_id") != pid for c in chs) and len(chs) > 0

    db = SessionLocal()
    try:
        db.expire_all()
        proj = db.get(Project, pid)
        assert proj is not None and proj.is_deleted is True  # 행은 보존(soft delete)
        assert db.query(Task).filter_by(project_id=pid).count() == 2
        assert db.query(ScheduleChange).filter(ScheduleChange.task_id.in_([a, b])).count() == 1
        assert db.query(Milestone).filter_by(project_id=pid).count() == 1
        assert db.query(WeeklyReport).filter_by(project_id=pid).count() == 1
        assert db.query(ProjectMember).filter_by(project_id=pid).count() >= 1
        # 열린 챌린지는 만료되고, 오늘 일일 리포트에서는 제거된다
        assert db.query(Challenge).filter_by(project_id=pid, status="open").count() == 0
        rep = db.query(DailyReport).filter_by(user_id=1, report_date=date.today()).first()
        assert "삭제 대상 프로젝트(soft)" not in (rep.content if rep else "")
        # 감사 로그 기록
        assert db.query(AuditLog).filter_by(action="delete", entity="Project", entity_id=pid).count() >= 1
    finally:
        db.close()


def test_hard_delete_project_admin_only_and_purges(client, admin, pm):
    """hard=true 삭제는 시스템 관리자만 가능하고 DB에서 프로젝트·연관 데이터를 완전히 제거한다."""
    h = _auth(admin["access_token"])
    hp = _auth(pm["access_token"])
    r = client.post("/projects", headers=h, json={"name": "하드 삭제 대상"})
    assert r.status_code == 200
    pid = r.json()["id"]
    client.post("/tasks", headers=h, json={"project_id": pid, "title": "A",
        "plan_start": "2027-02-01", "plan_end": "2027-02-05", "workload": 40})
    users = {u["username"]: u["id"] for u in client.get("/users", headers=h).json()}
    client.post(f"/projects/{pid}/members", headers=h, json={"user_id": users["pm_a"], "role_in_project": "manager"})

    # PM(관리자 아님)은 완전 삭제 불가, 프로젝트 유지
    r = client.delete(f"/projects/{pid}?hard=true", headers=hp)
    assert r.status_code == 403
    assert client.get(f"/projects/{pid}", headers=h).status_code == 200

    # 시스템 관리자는 완전 삭제 가능 → DB에서 제거
    r = client.delete(f"/projects/{pid}?hard=true", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["hard"] is True and body["purged"]["projects"] == 1
    assert client.get(f"/projects/{pid}", headers=h).status_code == 404

    from app.core.database import SessionLocal
    from app.models.entities import Project, Task

    db = SessionLocal()
    try:
        db.expire_all()
        assert db.get(Project, pid) is None
        assert db.query(Task).filter_by(project_id=pid).count() == 0
    finally:
        db.close()

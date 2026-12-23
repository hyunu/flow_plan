"""변경 리스크 도출(P1) 계약 테스트.

- 일정 변경 응답 impact에 결정적 risk(score/level/drivers)와
  what-if 시나리오(현재 / +3일 추가 작업 / +7일 추가 작업)가 포함된다.
- 악화 변경은 점수가 올라가고, 개선 변경은 LOW로 떨어진다.
- 30일 내 같은 태스크를 반복 변경하면 이력 통계와 빈번 변경 드라이버가 붙는다.
"""
from __future__ import annotations

from datetime import date, timedelta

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


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def client():
    return TestClient(app)


@pytest.fixture()
def admin(client):
    r = client.post("/auth/login", data={"username": "admin", "password": "admin123"})
    assert r.status_code == 200, r.text
    return r.json()


A_START = date.today() + timedelta(days=14)
A_END = A_START + timedelta(days=10)
B_START = A_END + timedelta(days=3)
B_END = B_START + timedelta(days=6)


def _setup_project(client, headers) -> tuple[int, int, int]:
    r = client.post("/projects", headers=headers, json={"name": "변경 리스크 테스트"})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    r = client.post("/tasks", headers=headers, json={
        "project_id": pid, "title": "A",
        "plan_start": A_START.isoformat(), "plan_end": A_END.isoformat(), "workload": 40,
    })
    assert r.status_code == 200, r.text
    a_id = r.json()["id"]
    r = client.post("/tasks", headers=headers, json={
        "project_id": pid, "title": "B",
        "plan_start": B_START.isoformat(), "plan_end": B_END.isoformat(), "workload": 24,
    })
    assert r.status_code == 200, r.text
    b_id = r.json()["id"]
    r = client.post("/dependencies", headers=headers, json={
        "predecessor_id": a_id, "successor_id": b_id, "dependency_type": "FS",
    })
    assert r.status_code == 200, r.text
    return pid, a_id, b_id


def test_impact_includes_risk_and_scenarios(client, admin):
    h = _auth(admin["access_token"])
    _pid, a_id, _b_id = _setup_project(client, h)

    # 시작일을 7일 연기 → 예측 완료 +7일, 영향 태스크 발생
    moved = (A_START + timedelta(days=7)).isoformat()
    r = client.put(f"/tasks/{a_id}", headers=h, json={"plan_start": moved, "change_reason": "리스크 테스트"})
    assert r.status_code == 200, r.text
    impact = r.json()["impact"]
    risk = impact.get("risk")
    assert risk, "impact에 risk가 없다"
    assert impact["forecast_delta_days"] > 0
    assert risk["score"] > 0
    assert risk["level"] in ("MEDIUM", "HIGH")
    kinds = [d["kind"] for d in risk["drivers"]]
    assert "finish_slip" in kinds
    assert "newly_delayed" in kinds

    # what-if 3점: 현재 / +3일 추가 작업 / +7일 추가 작업
    sc = risk["scenarios"]
    assert [s["key"] for s in sc] == ["base", "slip3", "slip7"]
    assert sc[0]["delta_days"] == 0
    assert sc[0]["finish"] == impact["forecast_after"]
    assert sc[1]["delta_days"] > 0
    assert sc[2]["delta_days"] >= sc[1]["delta_days"]

    # 이력 통계도 함께 남는다
    hist = risk["history"]
    assert hist["days"] == 30
    assert hist["task_changes"] >= 1
    assert hist["project_changes"] >= 1


def test_improving_change_is_low_risk(client, admin):
    h = _auth(admin["access_token"])
    _pid, a_id, _b_id = _setup_project(client, h)
    # 먼저 7일 연기해 두고
    r = client.put(f"/tasks/{a_id}", headers=h, json={"plan_start": (A_START + timedelta(days=7)).isoformat()})
    assert r.status_code == 200, r.text
    # 다시 원래 시작일로 앞당김(개선)
    r = client.put(f"/tasks/{a_id}", headers=h, json={"plan_start": A_START.isoformat()})
    assert r.status_code == 200, r.text
    impact = r.json()["impact"]
    assert impact["forecast_delta_days"] < 0
    risk = impact["risk"]
    assert risk["level"] == "LOW"
    assert risk["score"] == 0
    assert impact["newly_delayed_task_ids"] == []


def test_frequent_changes_are_flagged(client, admin):
    h = _auth(admin["access_token"])
    _pid, a_id, _b_id = _setup_project(client, h)

    for i, days in enumerate((3, 5, 7)):
        r = client.put(f"/tasks/{a_id}", headers=h, json={
            "plan_start": (A_START + timedelta(days=days)).isoformat(),
            "change_reason": f"연기 {i + 1}",
        })
        assert r.status_code == 200, r.text
    risk = r.json()["impact"]["risk"]
    assert risk["history"]["task_changes"] >= 3
    assert "frequent_changes" in [d["kind"] for d in risk["drivers"]]


# ---------- P2b: 변경 리스크 AI 해설 ----------
def _create_change(client, h):
    pid, a_id, _b_id = _setup_project(client, h)
    moved = (A_START + timedelta(days=7)).isoformat()
    r = client.put(f"/tasks/{a_id}", headers=h, json={"plan_start": moved, "change_reason": "해설 테스트"})
    assert r.status_code == 200, r.text
    impact = r.json()["impact"]
    hist = client.get(f"/tasks/{a_id}/history", headers=h).json()
    return pid, a_id, hist[0]["id"], impact


def test_change_comment_deterministic_and_cached(client, admin):
    h = _auth(admin["access_token"])
    pid, a_id, cid, impact = _create_change(client, h)

    r = client.post(f"/tasks/{a_id}/history/{cid}/risk-comment", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["basis"] == "deterministic"  # 테스트 환경은 mock provider
    assert body["reason"] == "mock"
    assert impact["forecast_after"] in body["comment"]
    assert "위험도" in body["comment"]

    # 캐시: 두 번째 호출은 같은 문장, 저장된 change_risk 분석은 1건
    r2 = client.post(f"/tasks/{a_id}/history/{cid}/risk-comment", headers=h)
    assert r2.status_code == 200
    assert r2.json()["comment"] == body["comment"]
    from app.models.entities import AIAnalysis

    db = SessionLocal()
    try:
        n = db.query(AIAnalysis).filter_by(project_id=pid, analysis_type="change_risk").count()
    finally:
        db.close()
    assert n == 1

    # 이력 응답에도 캐시된 해설이 실린다
    hist = client.get(f"/tasks/{a_id}/history", headers=h).json()
    assert hist[0]["risk_comment"] == body["comment"]
    assert hist[0]["risk_comment_basis"] == "deterministic"


def test_change_comment_ai_grounded_and_validated(client, admin, monkeypatch):
    """근거 숫자를 유지한 AI 해설은 basis=ai, 없는 숫자를 만들면 결정적 폴백."""
    import json as _json

    import app.services.ai_service as svc

    h = _auth(admin["access_token"])
    _pid, a_id, cid, impact = _create_change(client, h)
    good = (
        f"이 변경으로 예측 완료가 {impact['forecast_after']}로 {impact['forecast_delta_days']}일 밀렸습니다. "
        "임계경로의 후속 작업을 오늘 점검하세요."
    )

    class _GoodProvider:
        name = "fake"

        def generate(self, prompt, system=None, max_tokens=1500):
            return _json.dumps({"comment": good}, ensure_ascii=False)

    monkeypatch.setattr(svc, "get_ai_provider", lambda: _GoodProvider())
    r = client.post(f"/tasks/{a_id}/history/{cid}/risk-comment", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["basis"] == "ai" and body["reason"] == "ok"
    assert body["comment"] == good

    # 없는 숫자를 만드는 AI → 폴백(근거 숫자만 남은 결정적 문장)
    _pid2, a2, cid2, impact2 = _create_change(client, h)

    class _BadProvider:
        name = "fake"

        def generate(self, prompt, system=None, max_tokens=1500):
            return _json.dumps({"comment": "예상 완료가 2099-12-31로 999일 밀립니다."}, ensure_ascii=False)

    monkeypatch.setattr(svc, "get_ai_provider", lambda: _BadProvider())
    r = client.post(f"/tasks/{a2}/history/{cid2}/risk-comment", headers=h)
    body = r.json()
    assert body["basis"] == "deterministic-fallback"
    assert body["reason"] == "numbers_mismatch"
    assert "2099" not in body["comment"]
    assert impact2["forecast_after"] in body["comment"]

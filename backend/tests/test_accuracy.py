"""예측 정확도·리스크 적중 추적(P3) 계약 테스트."""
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


def test_forecast_accuracy_tracks_snapshots_errors_and_risk(client, admin):
    h = _auth(admin["access_token"])
    pid = client.post("/projects", headers=h, json={"name": "정확도 테스트"}).json()["id"]
    start = date.today() + timedelta(days=14)
    end = start + timedelta(days=10)
    a_id = client.post("/tasks", headers=h, json={
        "project_id": pid, "title": "A",
        "plan_start": start.isoformat(), "plan_end": end.isoformat(), "workload": 40,
    }).json()["id"]

    # 변경 전: 스냅샷·실제 완료·리스크 없음
    r = client.get(f"/projects/{pid}/forecast-accuracy", headers=h)
    assert r.status_code == 200, r.text
    acc = r.json()
    assert acc["forecast_count"] == 0
    assert acc["actual_finish"] is None and acc["mae_days"] is None
    assert acc["risk_changes"]["total"] == 0

    # 일정 변경 1: 시작 +7일 → 변경 전 예측 스냅샷 1건 + 리스크 기록
    r = client.put(f"/tasks/{a_id}", headers=h, json={"plan_start": (start + timedelta(days=7)).isoformat()})
    assert r.status_code == 200, r.text
    impact1 = r.json()["impact"]
    acc = client.get(f"/projects/{pid}/forecast-accuracy", headers=h).json()
    assert acc["forecast_count"] == 1
    assert acc["snapshots"][0]["forecast_finish"] == impact1["forecast_before"]
    assert acc["risk_changes"]["total"] == 1
    item = acc["risk_changes"]["items"][0]
    assert item["level"] == impact1["risk"]["level"]
    assert item["forecast_after"] == impact1["forecast_after"]
    assert item["worsened"] is False  # 변경 직후라 추가 악화 없음
    assert acc["forecast_shift_days"] is not None

    # 일정 변경 2: 추가로 7일 연기 → 이전 변경(변경 1)의 예측보다 현재 예측이 더 늦어짐
    r = client.put(f"/tasks/{a_id}", headers=h, json={"plan_start": (start + timedelta(days=14)).isoformat()})
    assert r.status_code == 200, r.text
    acc = client.get(f"/projects/{pid}/forecast-accuracy", headers=h).json()
    assert acc["forecast_count"] == 2
    first = next(i for i in acc["risk_changes"]["items"] if i["change_id"] != max(x["change_id"] for x in acc["risk_changes"]["items"]))
    assert first["worsened"] is True
    assert first["later_slip_days"] > 0

    # 완료: 잎 태스크가 모두 완료되고 실제 종료일이 있으면 실제 완료일·MAE·편향 산출
    today = date.today().isoformat()
    r = client.put(f"/tasks/{a_id}", headers=h, json={"status": "completed", "actual_start": today, "actual_end": today})
    assert r.status_code == 200, r.text
    acc = client.get(f"/projects/{pid}/forecast-accuracy", headers=h).json()
    assert acc["actual_finish"] == today
    assert acc["mae_days"] is not None and acc["mae_days"] > 0
    assert acc["bias_days"] is not None and acc["bias_days"] > 0  # 예측이 실제보다 늦게(비관적)

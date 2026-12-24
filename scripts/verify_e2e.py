"""Flow Plan E2E 검증 스크립트 (실서버 대상).

신규 프로젝트 2개를 만들어 관리자·PM·멤버·비멤버 시나리오로 다음을 검증한다.
- 일정 엔진(계획/예측 완료일, 임계경로, 같은 담당자 병렬 태스크 leveling)
- 일정 변경 영향(전/후 예측·영향 태스크 전파), 결정적 변경 리스크, what-if 3점
- 변경 이력 project_impact 저장, AI 변경 리스크 해설(근거 검증)
- RBAC(멤버 기본정보 수정 403, 비멤버 접근 403), 낙관적 잠금(revision 409)
- 편집 중 표시(presence) 공유
- AI 위험 브리핑, 완료 후 예측 정확도(MAE·편향), 변경 리스크 적중 추적
- 진행 중 정체(백로그) 속도 보정으로 예측 지연 반영

사용법:
    backend/.venv/bin/python scripts/verify_e2e.py
    FLOWPLAN_BASE_URL=http://localhost:8000/api backend/.venv/bin/python scripts/verify_e2e.py
    backend/.venv/bin/python scripts/verify_e2e.py --keep   # 프로젝트를 지우지 않음

환경변수(기본값은 시드 계정):
    FLOWPLAN_BASE_URL   기본 http://100.85.245.79:50004/api
    FLOWPLAN_ADMIN      기본 admin / admin123
    FLOWPLAN_PM         기본 pm_a / pm123
    FLOWPLAN_MEMBER     기본 dev_back / member123
    FLOWPLAN_OUTSIDER   기본 dev_fe / member123  (프로젝트 비멤버)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, timedelta

import httpx

DEFAULT_BASE = "http://100.85.245.79:50004/api"


class Verifier:
    def __init__(self, base_url: str, keep: bool):
        self.c = httpx.Client(base_url=base_url.rstrip("/"), timeout=180)
        self.keep = keep
        self.results: list[tuple[str, bool]] = []

    def check(self, name: str, cond: bool, detail: object = "") -> None:
        ok = bool(cond)
        self.results.append((name, ok))
        print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail != "" else ""))

    def login(self, username: str, password: str) -> dict:
        r = self.c.post("/auth/login", data={"username": username, "password": password})
        r.raise_for_status()
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    @staticmethod
    def wd_add(d: date, n: int) -> date:
        cur = d
        while n > 0:
            cur += timedelta(days=1)
            if cur.weekday() < 5:
                n -= 1
        return cur

    def run(self) -> int:
        cfg = lambda k, d: os.environ.get(k, d)  # noqa: E731
        admin_user, admin_pw = cfg("FLOWPLAN_ADMIN", "admin:admin123").split(":", 1)
        pm_user, pm_pw = cfg("FLOWPLAN_PM", "pm_a:pm123").split(":", 1)
        mem_user, mem_pw = cfg("FLOWPLAN_MEMBER", "dev_back:member123").split(":", 1)
        out_user, out_pw = cfg("FLOWPLAN_OUTSIDER", "dev_fe:member123").split(":", 1)

        ha = self.login(admin_user, admin_pw)
        hpm = self.login(pm_user, pm_pw)
        hdev = self.login(mem_user, mem_pw)
        hout = self.login(out_user, out_pw)

        users = {u["username"]: u["id"] for u in self.c.get("/users", headers=ha).json()}
        pm_id, dev_id = users[pm_user], users[mem_user]
        today = date.today()

        # ===== 프로젝트 A: 신제품 출시 =====
        r = self.c.post("/projects", headers=ha, json={"name": "검증: 신제품 출시 프로젝트"})
        r.raise_for_status()
        pid = r.json()["id"]
        for uid in (pm_id, dev_id):
            self.c.post(f"/projects/{pid}/members", headers=ha,
                        json={"user_id": uid, "role_in_project": "member"}).raise_for_status()

        s = self.wd_add(today, 2)

        def mk(title, a, b, w, assignee=None, hours=0):
            rr = self.c.post("/tasks", headers=ha, json={
                "project_id": pid, "title": title,
                "plan_start": a.isoformat(), "plan_end": b.isoformat(), "workload": w,
            })
            rr.raise_for_status()
            tid = rr.json()["id"]
            if assignee:
                self.c.post(f"/tasks/{tid}/assignments", headers=ha,
                            json={"user_id": assignee, "workload_hours": hours}).raise_for_status()
            return tid

        t1 = mk("요구사항 정의", s, self.wd_add(s, 2), 24, pm_id, 24)
        t2 = mk("시스템 설계", self.wd_add(s, 3), self.wd_add(s, 4), 16, dev_id, 16)
        t3 = mk("핵심 기능 구현", self.wd_add(s, 5), self.wd_add(s, 10), 48, dev_id, 48)
        t4 = mk("통합 테스트", self.wd_add(s, 11), self.wd_add(s, 13), 24, pm_id, 24)
        t5 = mk("문서화(병렬)", self.wd_add(s, 5), self.wd_add(s, 8), 32, dev_id, 32)
        for p, succ in ((t1, t2), (t2, t3), (t3, t4)):
            self.c.post("/dependencies", headers=ha, json={
                "predecessor_id": p, "successor_id": succ, "dependency_type": "FS",
            }).raise_for_status()

        sa = self.c.get(f"/projects/{pid}/schedule-analysis", headers=ha).json()
        self.check("A1 일정 엔진: 계획/예측 완료일 산출",
                   bool(sa["planned_finish"] and sa["forecast_finish"]),
                   f"{sa['planned_finish']} / {sa['forecast_finish']}")
        crit_ids = {x["task_id"] for x in sa["forecast_critical_path"]}
        self.check("A2 같은 담당자 병렬 태스크(문서화)가 leveling으로 예측 임계경로가 됨",
                   t5 in crit_ids, [x["title"] for x in sa["forecast_critical_path"]])

        # 시나리오 1: PM이 선행 없는 첫 태스크 시작일을 2작업일 연기
        task1 = self.c.get(f"/tasks/{t1}", headers=hpm).json()
        r = self.c.put(f"/tasks/{t1}", headers=hpm, json={
            "plan_start": self.wd_add(s, 2).isoformat(),
            "change_reason": "외부 API 일정 변경",
            "expected_revision": task1["revision"],
        })
        self.check("B1 PM 일정 변경 저장", r.status_code == 200, r.status_code)
        imp = r.json().get("impact") or {}
        self.check("B2 변경 영향(예측 완료 변화·영향 태스크 전파)",
                   imp.get("forecast_delta_days", 0) > 0
                   and t1 in imp.get("affected_task_ids", [])
                   and t4 in imp.get("affected_task_ids", []),
                   f"delta={imp.get('forecast_delta_days')} affected={imp.get('affected_task_ids')}")
        risk = imp.get("risk") or {}
        sc = risk.get("scenarios") or []
        self.check("B3 결정적 리스크 점수·등급·드라이버",
                   risk.get("score", 0) > 0 and risk.get("level") in ("MEDIUM", "HIGH")
                   and "finish_slip" in [d["kind"] for d in risk.get("drivers", [])],
                   f"{risk.get('level')} {risk.get('score')}점")
        self.check("B4 what-if 3점 시나리오(현재/+3일/+7일)",
                   [x["key"] for x in sc] == ["base", "slip3", "slip7"]
                   and sc[2]["delta_days"] >= sc[1]["delta_days"] > 0,
                   [(x["label"], x["finish"], x["delta_days"]) for x in sc])

        hist = self.c.get(f"/tasks/{t1}/history", headers=hpm).json()
        cid = hist[0]["id"]
        stored = json.loads(hist[0]["project_impact"] or "{}")
        self.check("B5 변경 이력에 project_impact 저장",
                   stored.get("risk", {}).get("level") == risk.get("level")
                   and hist[0]["reason"] == "외부 API 일정 변경")
        rc = self.c.post(f"/tasks/{t1}/history/{cid}/risk-comment", headers=hpm)
        body = rc.json() if rc.status_code == 200 else {}
        self.check("B6 변경 AI 리스크 해설 생성",
                   rc.status_code == 200 and bool(body.get("comment"))
                   and body.get("basis") in ("ai", "deterministic-fallback", "deterministic"),
                   f"basis={body.get('basis')} reason={body.get('reason')} len={len(body.get('comment') or '')}")

        t3_now = self.c.get(f"/tasks/{t3}", headers=hpm).json()
        r_dep = self.c.put(f"/tasks/{t3}", headers=hpm, json={
            "plan_start": self.wd_add(s, 9).isoformat(),
            "change_reason": "의존 태스크 시작일 연기",
            "expected_revision": t3_now["revision"],
        })
        imp_dep = r_dep.json().get("impact") if r_dep.status_code == 200 else {}
        self.check("B7 의존 태스크 시작일 연기는 pull-in 규칙상 예측 변화 0(설계 사양)",
                   r_dep.status_code == 200 and imp_dep.get("forecast_delta_days") == 0,
                   f"delta={imp_dep.get('forecast_delta_days')}")

        # 시나리오 2: 역할 권한 + 동시 편집 충돌(낙관적 잠금) + 진척 보고
        cur = self.c.get(f"/tasks/{t3}", headers=hpm).json()["revision"]
        r_basic = self.c.put(f"/tasks/{t3}", headers=hdev,
                             json={"status": "in_progress", "expected_revision": cur})
        self.check("C0 멤버의 기본정보(상태) 수정은 권한 거부(403)",
                   r_basic.status_code == 403, r_basic.json().get("detail"))
        r1 = self.c.put(f"/tasks/{t3}", headers=hpm,
                        json={"status": "in_progress", "expected_revision": cur})
        self.check("C1 먼저 저장한 PM 성공", r1.status_code == 200, r1.status_code)
        r2 = self.c.put(f"/tasks/{t3}", headers=hdev,
                        json={"effective_progress": 30, "change_reason": "진척 보고", "expected_revision": cur})
        self.check("C2 멤버가 낡은 revision으로 저장 시도 → 409 차단",
                   r2.status_code == 409, r2.json().get("detail"))
        latest = self.c.get(f"/tasks/{t3}", headers=hdev).json()["revision"]
        r3 = self.c.put(f"/tasks/{t3}", headers=hdev, json={
            "effective_progress": 40, "change_reason": "진척률 보정", "expected_revision": latest,
        })
        self.check("C3 최신 revision으로 재시도 + 멤버 진척 보고",
                   r3.status_code == 200 and r3.json().get("impact") is None
                   and r3.json()["effective_progress"] == 40,
                   f"rev={r3.json().get('revision')}")

        # 시나리오 3: 편집 중(presence)
        self.c.post(f"/projects/{pid}/presence", headers=hdev, json={"task_id": t3}).raise_for_status()
        rows = self.c.get(f"/projects/{pid}/presence", headers=hpm).json()
        seen = [x for x in rows if not x.get("is_self")]
        self.check("D1 멤버 편집 중 표시가 PM에게 공유",
                   any(x["user_id"] == dev_id and x["task_id"] == t3 for x in seen),
                   [(x["user_name"], x["task_id"], x["is_self"]) for x in seen])
        self.c.delete(f"/projects/{pid}/presence", headers=hdev)

        # 시나리오 4: 비멤버 접근 차단
        r = self.c.get(f"/projects/{pid}", headers=hout)
        self.check("E1 프로젝트 비멤버 접근 차단(403)", r.status_code == 403, r.status_code)

        # 시나리오 5: AI 위험 브리핑
        r = self.c.post(f"/projects/{pid}/ai-risk-analysis", headers=ha)
        data = {}
        if r.status_code == 200:
            try:
                data = json.loads(r.json().get("content") or "{}")
            except Exception:
                data = {}
        self.check("F1 AI 위험 브리핑 JSON 생성",
                   r.status_code == 200 and bool(data.get("headline"))
                   and data.get("basis") in ("deterministic", "ai"),
                   f"basis={data.get('basis')} headline={(data.get('headline') or '')[:60]}")

        # 시나리오 6: 완료 후 정확도·리스크 적중
        for tid in (t1, t2, t3, t5, t4):
            cur_task = self.c.get(f"/tasks/{tid}", headers=ha).json()
            self.c.put(f"/tasks/{tid}", headers=ha, json={
                "status": "completed", "actual_start": today.isoformat(),
                "actual_end": today.isoformat(), "effective_progress": 100,
                "expected_revision": cur_task["revision"],
            }).raise_for_status()
        acc = self.c.get(f"/projects/{pid}/forecast-accuracy", headers=ha).json()
        self.check("G1 완료 후 예측 정확도(실제 완료일·MAE·편향)",
                   acc.get("actual_finish") == today.isoformat()
                   and acc.get("mae_days") is not None and acc.get("bias_days") is not None,
                   f"actual={acc.get('actual_finish')} mae={acc.get('mae_days')} bias={acc.get('bias_days')}")
        by_lvl = acc.get("risk_changes", {}).get("by_level", {})
        self.check("G2 변경 리스크 적중 추적 기록(HIGH/MEDIUM 포함)",
                   acc.get("risk_changes", {}).get("total", 0) >= 1
                   and ("HIGH" in by_lvl or "MEDIUM" in by_lvl), by_lvl)
        dash = self.c.get(f"/dashboard/projects/{pid}", headers=ha).json()
        self.check("G3 대시보드 최근 변경·이전 예측 스냅샷",
                   bool(dash.get("recent_changes")) and dash.get("prev_forecast_finish") is not None,
                   f"recent={len(dash.get('recent_changes') or [])} prev={dash.get('prev_forecast_finish')}")

        # ===== 프로젝트 B: 지연 정체(백로그) =====
        rb = self.c.post("/projects", headers=ha, json={"name": "검증: 레거시 시스템 전환(지연)"})
        rb.raise_for_status()
        pid2 = rb.json()["id"]
        self.c.post(f"/projects/{pid2}/members", headers=ha,
                    json={"user_id": dev_id, "role_in_project": "member"}).raise_for_status()
        rb1 = self.c.post("/tasks", headers=ha, json={
            "project_id": pid2, "title": "레거시 데이터 이관",
            "plan_start": (today - timedelta(days=45)).isoformat(),
            "plan_end": (today - timedelta(days=7)).isoformat(), "workload": 200,
        }).json()["id"]
        self.c.post(f"/tasks/{rb1}/assignments", headers=ha,
                    json={"user_id": dev_id, "workload_hours": 200}).raise_for_status()
        latest_b = self.c.get(f"/tasks/{rb1}", headers=ha).json()["revision"]
        self.c.put(f"/tasks/{rb1}", headers=ha, json={
            "status": "in_progress", "effective_progress": 20, "expected_revision": latest_b,
        }).raise_for_status()
        sab = self.c.get(f"/projects/{pid2}/schedule-analysis", headers=ha).json()
        self.check("H1 백로그(계획 100% vs 실제 20%) 속도 보정 → 예측이 계획보다 늦어짐",
                   sab.get("schedule_delay_days", 0) > 0,
                   f"planned={sab['planned_finish']} forecast={sab['forecast_finish']} "
                   f"delay={sab.get('schedule_delay_days')} plan%={sab['plan_progress']} actual%={sab['actual_progress']}")
        db2 = self.c.get(f"/dashboard/projects/{pid2}", headers=ha).json()
        self.check("H2 대시보드 예측·지연 구간·위험 등급",
                   db2["forecast_finish"] > db2["planned_finish"]
                   and db2["expected_delay_days"] > 0
                   and db2["risk_level"] in ("WARNING", "CRITICAL"),
                   f"planned={db2['planned_finish']} forecast={db2['forecast_finish']} "
                   f"delay={db2['expected_delay_days']} risk={db2['risk_level']}")

        # 시나리오 7: 관리자 챌린지·일일 리포트 생성 (삭제된 프로젝트 멤버십만 있어도 활성 프로젝트 기준)
        rc = self.c.post("/challenges/generate", headers=ha)
        chs = rc.json() if rc.status_code == 200 else []
        self.check("I1 관리자 오늘의 챌린지 생성", rc.status_code == 200 and len(chs) > 0, f"{len(chs)}건")
        rrep = self.c.post("/reports/daily/generate", headers=ha)
        content = (rrep.json().get("content") or "") if rrep.status_code == 200 else ""
        self.check("I2 관리자 일일 리포트 생성(활성 프로젝트 내용 포함)",
                   rrep.status_code == 200 and "볼 프로젝트가 없습니다" not in content
                   and "검증: 신제품 출시 프로젝트" in content, f"len={len(content)}")

        if self.keep:
            print(f"KEEP project ids: {pid}, {pid2}")
        else:
            for p in (pid, pid2):
                # E2E 잔여물이 남지 않도록 관리자 hard 삭제(DB 완전 삭제) 사용
                r = self.c.delete(f"/projects/{p}?hard=true", headers=ha)
                self.check(f"Z hard cleanup project {p}", r.status_code == 200 and r.json().get("hard") is True, r.status_code)
                gone = self.c.get(f"/projects/{p}", headers=ha)
                self.check(f"Z2 삭제한 프로젝트는 조회 불가(404)", gone.status_code == 404, gone.status_code)

        passed = sum(1 for _, ok in self.results if ok)
        print(f"\nSUMMARY: {passed}/{len(self.results)} passed")
        return 0 if passed == len(self.results) else 1


def main() -> None:
    ap = argparse.ArgumentParser(description="Flow Plan 실서버 E2E 검증")
    ap.add_argument("--base-url", default=os.environ.get("FLOWPLAN_BASE_URL", DEFAULT_BASE))
    ap.add_argument("--keep", action="store_true", help="검증 프로젝트를 삭제하지 않고 남긴다")
    args = ap.parse_args()
    sys.exit(Verifier(args.base_url, args.keep).run())


if __name__ == "__main__":
    main()

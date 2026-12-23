"""컨테이너 안에서 실행하는 SQLite 온라인 백업 스크립트.

사용 예 (호스트 cron):
    docker exec -i flow-plan-backend python - < /srv/services/flow-plan/app/deploy/backup.py

- /app/data/flow_plan.db 를 sqlite3 backup API로 일관되게 복사한다(서비스 중에도 안전).
- 백업은 /app/data/backups/flow_plan_YYYYMMDD-HHMMSS.db (같은 named volume → 재배포에도 유지).
- 최근 14개만 남기고 오래된 파일은 삭제한다.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

SRC = "/app/data/flow_plan.db"
DEST_DIR = Path("/app/data/backups")
KEEP = 14


def main() -> None:
    if not Path(SRC).exists():
        raise SystemExit(f"source db not found: {SRC}")
    DEST_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = DEST_DIR / f"flow_plan_{stamp}.db"

    src = sqlite3.connect(SRC)
    dst = sqlite3.connect(dest)
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()

    backups = sorted(DEST_DIR.glob("flow_plan_*.db"))
    for old in backups[:-KEEP]:
        old.unlink(missing_ok=True)
    kept = sorted(DEST_DIR.glob("flow_plan_*.db"))
    print(f"backup ok: {dest} ({dest.stat().st_size} bytes), kept {len(kept)}")


if __name__ == "__main__":
    main()

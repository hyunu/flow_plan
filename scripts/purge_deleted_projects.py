"""soft delete된 프로젝트의 잔여 데이터를 일괄 제거한다(1회성 마이그레이션용).

컨테이너에서 실행:
    docker exec -i flow-plan-backend python - < /srv/services/flow-plan/app/scripts/purge_deleted_projects.py
"""
from app.core.database import SessionLocal
from app.services.project_purge import purge_deleted_projects


def main() -> None:
    db = SessionLocal()
    try:
        rows = purge_deleted_projects(db)
        for row in rows:
            print(f"purged project {row['project_id']}: {row['purged']}")
        print(f"done: {len(rows)} deleted project(s) purged")
    finally:
        db.close()


if __name__ == "__main__":
    main()

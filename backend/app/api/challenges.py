from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.ratelimit import rate_limit
from app.core.security import get_current_user
from app.models.entities import Challenge, ChallengeResponse, Notification, Project, User
from app.schemas import ChallengeRead, ChallengeResponseCreate, ChallengeResponseRead
from app.services.ai_service import generate_user_challenges

router = APIRouter(prefix="/challenges", tags=["challenges"])


def _is_stub_message(text: str | None) -> bool:
    t = text or ""
    return t.startswith("[Mock") or "요청 맥락:" in t or "Daily Challenge 한 문장" in t


_PRIORITY_RANK = {"CRITICAL": 0, "WARNING": 1, "ATTENTION": 2, "NORMAL": 3}


@router.get("", response_model=list[ChallengeRead])
def list_my_challenges(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """열린 챌린지를 위험도 순으로 반환한다(같은 등급은 최근 생성 순)."""
    rows = (
        db.query(Challenge)
        .join(Project, Challenge.project_id == Project.id)
        .filter(Challenge.user_id == user.id, Challenge.status == "open", Project.is_deleted.is_(False))
        .order_by(Challenge.created_at.desc())
        .all()
    )
    return sorted(rows, key=lambda c: (_PRIORITY_RANK.get(c.priority, 9), -c.id))


@router.post("/generate", response_model=list[ChallengeRead], dependencies=[Depends(rate_limit(10, 300, "ai"))])
def generate_challenges(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    generate_user_challenges(db, user)
    return (
        db.query(Challenge)
        .filter_by(user_id=user.id, status="open")
        .order_by(Challenge.created_at.desc())
        .all()
    )


@router.get("/{challenge_id}", response_model=ChallengeRead)
def get_challenge(challenge_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ch = db.get(Challenge, challenge_id)
    if not ch or ch.user_id != user.id:
        raise HTTPException(status_code=404, detail="Challenge를 찾을 수 없습니다.")
    return ch


@router.post("/{challenge_id}/response", response_model=ChallengeResponseRead)
def respond(challenge_id: int, body: ChallengeResponseCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    ch = db.get(Challenge, challenge_id)
    if not ch or ch.user_id != user.id:
        raise HTTPException(status_code=404, detail="Challenge를 찾을 수 없습니다.")
    resp = ChallengeResponse(challenge_id=ch.id, user_id=user.id, response=body.response)
    db.add(resp)
    ch.status = "answered"
    if ch.task_id:
        db.query(Notification).filter_by(
            user_id=user.id, type="challenge", link=f"/tasks/{ch.task_id}"
        ).update({"is_hidden": True, "is_read": True})
    db.commit()
    db.refresh(resp)
    return ChallengeResponseRead(id=resp.id, challenge_id=resp.challenge_id, user_id=resp.user_id, response=resp.response, created_at=resp.created_at)
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import api_router
from app.core.audit_context import get_pending_ids, get_request_meta, reset
from app.core.request_logging import RequestLogMiddleware
from app.core.config import settings
from app.core.database import Base, SessionLocal, engine, ensure_schema
from app import models  # noqa: F401  (모델 등록)
from app.services.challenge_scheduler import challenge_sync_loop

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

Base.metadata.create_all(bind=engine)
ensure_schema()

# 첫 실행 시 DB가 비어 있으면 시드 데이터 자동 생성 (멱등)
if settings.seed_on_startup:
    from app.core.database import SessionLocal as _SL
    from app.seed import seed as _seed

    try:
        _seed(_SL())
    except Exception:
        pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    stop = asyncio.Event()
    task = asyncio.create_task(challenge_sync_loop(stop))
    yield
    stop.set()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    description="AI 기반 프로젝트 일정·진척 관리 시스템 API",
    lifespan=lifespan,
)

# CORS: 기본은 로컬 개발(Vite)·데스크톱 WebView(localhost/127.0.0.1 모든 포트)만 허용한다.
# 배포본은 Nginx가 같은 오리진에서 /api를 프록시하므로 CORS가 필요 없다.
# 다른 도메인에서 직접 호출해야 하면 CORS_ORIGINS에 쉼표로 구분해 추가한다.
_cors_extra = [o.strip().rstrip("/") for o in (settings.cors_origins or "").split(",") if o.strip()]
if "*" in _cors_extra:
    _cors_opts = {"allow_origins": ["*"], "allow_origin_regex": None}
else:
    _cors_opts = {
        "allow_origins": _cors_extra,
        "allow_origin_regex": r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    }

app.add_middleware(RequestLogMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    **_cors_opts,
)


@app.middleware("http")
async def audit_context_middleware(request, call_next):
    """요청 메타데이터(IP/UA/Method/Path/User)를 Audit 컨텍스트에 기록.

    응답 완료 후 Audit Log의 result(HTTP 상태)를 일괄 반영한다.
    """
    reset()
    meta = {
        "method": request.method,
        "path": request.url.path,
        "ip": request.client.host if request.client else "unknown",
        "user_agent": (request.headers.get("user-agent") or "")[:250],
    }
    get_request_meta().update(meta)
    request.state.user_id = None

    # Bearer 토큰에서 user_id 추출(Rate Limit key용, 검증은 각 엔드포인트가 수행)
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        try:
            from jose import jwt as _jwt

            payload = _jwt.decode(auth[7:], settings.secret_key, algorithms=[settings.algorithm])
            if payload.get("type") == "access":
                request.state.user_id = int(payload.get("sub", 0))
        except Exception:
            pass

    try:
        response = await call_next(request)
    except Exception as exc:  # 500으로 응답되는 경우에도 result 기록
        response = None
        raise exc
    finally:
        pending = get_pending_ids()
        if pending:
            db = SessionLocal()
            try:
                for log_id in pending:
                    log = db.get(models.AuditLog, log_id)
                    if log and log.result is None:
                        log.result = response.status_code if response is not None else 500
                db.commit()
            except Exception:
                db.rollback()
            finally:
                db.close()
    return response


app.include_router(api_router)


@app.get("/health")
def health():
    return {"status": "ok", "app": settings.app_name}
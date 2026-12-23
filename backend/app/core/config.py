from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Flow Plan"
    debug: bool = False
    # 로컬 SQLite DB는 backend/data/ 폴더에서 관리 (test는 DATABASE_URL 오버라이드)
    database_url: str = "sqlite:///./data/flow_plan.db"
    # 개발: 빈 DB면 데모 계정·프로젝트 자동 생성. 설치본은 SEED_ON_STARTUP=false.
    seed_on_startup: bool = True

    # JWT
    secret_key: str = "change-me-in-production"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30  # 짧은 만료 시간(§43.1)
    refresh_token_expire_days: int = 7

    # AI Provider
    ai_provider: str = "openai"  # openai | anthropic | clova | gemini | mock
    # 리포트/챌린지 문구를 AI로 다듬을지. 기본 꺼짐(숫자 변형 위험·호출량 절약).
    ai_report_polish: bool = False
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-3-5-haiku-latest"
    clova_api_key: str | None = None
    clova_gateway_url: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.6-flash"
    ai_timeout_seconds: int = 60

    # 오늘의 챌린지: 백엔드가 전 사용자 대상으로 다시 만드는 주기(분). 최소 5분.
    challenge_sync_minutes: int = 60

    # CORS 추가 허용 origin(쉼표 구분). 기본은 로컬 개발·데스크톱(localhost/127.0.0.1 모든 포트)만 허용하고,
    # 그 외 도메인에서 직접 호출해야 하면 여기에 적는다. "*"는 전체 허용(비권장).
    cors_origins: str = ""


settings = Settings()
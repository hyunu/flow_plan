import os
import tempfile

import pytest

os.environ["AI_PROVIDER"] = "mock"  # 테스트는 외부 AI를 호출하지 않는다
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test_flowplan.db"


@pytest.fixture(autouse=True)
def _reset_rate_limit_between_tests():
    """테스트 간 로그인 Rate Limit 누적을 막는다(각 테스트가 admin 로그인 픽처를 씀)."""
    from app.core.ratelimit import _backend

    if hasattr(_backend, "reset"):
        _backend.reset()
    yield
    if hasattr(_backend, "reset"):
        _backend.reset()

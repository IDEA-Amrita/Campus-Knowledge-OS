from unittest.mock import patch

from redis.exceptions import ConnectionError as RedisConnectionError

from app.api.v1.health import WORKER_HEARTBEAT
from app.core.config import get_settings
from app.core.redis import get_redis
from app.main import create_app


async def test_health_reports_each_part(client):
    waiting = (await client.get("/health")).json()
    assert (waiting["status"], waiting["checks"]["worker"]) == ("degraded", "not_running")
    await get_redis().set(WORKER_HEARTBEAT, "1", ex=5)
    healthy = await client.get("/health")
    assert healthy.status_code == 200 and healthy.json()["status"] == "ok"
    assert healthy.json()["providers"]["embeddings"] == {"provider": "local_bge", "dimensions": 768}


async def test_errors_share_one_shape(client):
    missing = await client.get("/nowhere")
    invalid = await client.post("/auth/login", json={"email": "not-an-email", "password": "hunter2-secret"})
    for response, status, code in ((missing, 404, "NOT_FOUND"), (invalid, 422, "VALIDATION_ERROR")):
        body = response.json()
        assert response.status_code == status and body["code"] == code
        assert set(body) == {"code", "message", "details", "request_id"}
        assert body["request_id"] == response.headers["X-Request-ID"]
    assert "hunter2-secret" not in invalid.text


async def test_crashes_do_not_leak_details(client):
    with patch("app.services.auth_service.login", side_effect=RuntimeError("secret detail")):
        response = await client.post("/auth/login", json={"email": "a@amrita.edu", "password": "x"})
    assert response.status_code == 500 and response.json()["code"] == "INTERNAL_ERROR"
    assert "secret detail" not in response.text


async def test_requests_are_refused_while_sign_outs_cannot_be_checked(client, sign_in):
    session = await sign_in("student.cse@amrita.edu")
    with patch("app.services.auth_service.is_revoked", side_effect=RedisConnectionError("down")):
        response = await client.get("/auth/me", headers=session["headers"])
    assert response.status_code == 503


async def test_the_browser_may_use_every_kind_of_request(client):
    """The page and the API have different addresses, so the browser asks first."""
    used = {method.upper() for path in create_app().openapi()["paths"].values() for method in path}
    for method in used:
        asked = {"Origin": get_settings().cors_origins[0], "Access-Control-Request-Method": method}
        response = await client.options("/classes/updates", headers=asked)
        assert response.status_code == 200, method

"""The error handlers on their own, with a tiny app."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.errors import ApiError, register_error_handlers
from app.models.contracts import ErrorCode

app = FastAPI()
register_error_handlers(app)


@app.get("/api-error")
def raise_api_error():
    raise ApiError(ErrorCode.DATA_UNAVAILABLE, "Data is being refreshed.", {"retry": True})


@app.get("/boom")
def boom():
    return 1 / 0


client = TestClient(app, raise_server_exceptions=False)


def test_api_error_uses_the_status_for_its_code():
    resp = client.get("/api-error")
    assert resp.status_code == 503
    assert resp.json() == {
        "error": {
            "code": "data_unavailable",
            "message": "Data is being refreshed.",
            "details": {"retry": True},
        }
    }


def test_unexpected_error_does_not_leak_details():
    resp = client.get("/boom")
    assert resp.status_code == 500
    body = resp.json()
    assert body["error"]["code"] == "internal_error"
    assert "division" not in resp.text and "ZeroDivisionError" not in resp.text


def test_method_not_allowed_keeps_its_status_but_uses_the_standard_shape():
    resp = client.post("/api-error")
    assert resp.status_code == 405
    assert set(resp.json()) == {"error"}

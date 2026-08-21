"""Tests for the /ops bearer-token gate."""
import pytest
from fastapi import HTTPException
from starlette.requests import Request

import ops
from ops import require_bearer


def request_with(headers: dict) -> Request:
    scope = {
        "type": "http",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    }
    return Request(scope)


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(ops, "OPS_BEARER_TOKEN", "s3cret")


def expect_status(request, status_code):
    with pytest.raises(HTTPException) as exc:
        require_bearer(request)
    assert exc.value.status_code == status_code


def test_unconfigured_token_disables_the_api(monkeypatch):
    monkeypatch.setattr(ops, "OPS_BEARER_TOKEN", "")
    # 503, not 401: nothing the caller presents can ever succeed.
    expect_status(request_with({"Authorization": "Bearer anything"}), 503)


def test_valid_token_passes(token):
    assert require_bearer(request_with({"Authorization": "Bearer s3cret"})) is None


def test_missing_header(token):
    expect_status(request_with({}), 401)


def test_wrong_scheme(token):
    expect_status(request_with({"Authorization": "Basic s3cret"}), 401)


def test_wrong_token(token):
    expect_status(request_with({"Authorization": "Bearer wrong"}), 401)


def test_prefix_of_real_token_fails(token):
    expect_status(request_with({"Authorization": "Bearer s3c"}), 401)


def test_surrounding_whitespace_is_tolerated(token):
    assert require_bearer(request_with({"Authorization": "Bearer s3cret  "})) is None

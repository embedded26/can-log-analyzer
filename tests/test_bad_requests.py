"""Requests that a client gets wrong are refused; they never crash the service."""

import pytest

BIG_ID = 2**40  # does not fit into the 32-bit column of PostgreSQL


@pytest.mark.parametrize("key", ["schlüssel", "\xff" * 20, ""])
def test_key_that_is_not_ascii_is_refused(client, key):
    r = client.get("/api/v1/runs", headers={"X-API-Key": key.encode("latin-1")})
    assert r.status_code == 401


def test_id_out_of_range_is_a_client_error(client):
    assert client.get(f"/api/v1/runs/{BIG_ID}").status_code in (404, 422)


def test_rejected_infinity_is_reported(client):
    r = client.post(
        "/api/v1/runs", content='{"name": Infinity}', headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 422


@pytest.mark.parametrize("sent", ["length", "chunks"])
def test_large_body_without_the_key_is_refused(client, sent):
    body = b" " * (1024 * 1024 + 1)
    content = body if sent == "length" else iter([body[:1000], body[1000:]])
    headers = {"X-API-Key": "wrong", "Content-Type": "multipart/form-data; boundary=x"}
    r = client.post("/api/v1/runs", content=content, headers=headers)
    assert r.status_code == 413

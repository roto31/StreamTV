"""Plex library browse/import API is retired."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from streamtv.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_plex_libraries_retired(client: TestClient) -> None:
    resp = client.get("/api/plex/libraries")
    assert resp.status_code == 404


def test_plex_from_rating_key_retired(client: TestClient) -> None:
    resp = client.post("/api/media/plex/from-rating-key", json={"rating_key": "1"})
    assert resp.status_code == 404

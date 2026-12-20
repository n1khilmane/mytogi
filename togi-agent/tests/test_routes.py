"""Tests for agent API routes."""
import pytest
from fastapi.testclient import TestClient
from app.main import app


client = TestClient(app)


def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"] == "togi-agent"


def test_chat_message_requires_auth():
    response = client.post("/api/chat/message", json={"message": "hello"})
    assert response.status_code in (401, 403)


def test_sessions_requires_auth():
    response = client.get("/api/chat/sessions")
    assert response.status_code in (401, 403)


def test_pending_actions_requires_auth():
    response = client.get("/api/chat/pending-actions")
    assert response.status_code in (401, 403)

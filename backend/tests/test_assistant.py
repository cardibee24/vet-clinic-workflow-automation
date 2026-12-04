import pytest



@pytest.fixture()
def auth_headers(client, user):
    login = client.post("/api/auth/login", json={"email": user.email, "password": "hunter2"})
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_assistant_policy_intent(client, auth_headers, monkeypatch):
    def fake_run_assistant(db, message, actor=None):
        assert message == "what's the cancellation fee?"
        return {"intent": "policy", "reply": "It's $35 for a late cancellation."}

    monkeypatch.setattr("app.api.assistant.run_assistant", fake_run_assistant)

    response = client.post(
        "/api/assistant",
        json={"message": "what's the cancellation fee?"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["intent"] == "policy"
    assert body["reply"] == "It's $35 for a late cancellation."


def test_assistant_booking_intent(client, auth_headers, monkeypatch):
    def fake_run_assistant(db, message, actor=None):
        return {"intent": "booking", "reply": "Tuesday at 2pm is available."}

    monkeypatch.setattr("app.api.assistant.run_assistant", fake_run_assistant)

    response = client.post(
        "/api/assistant",
        json={"message": "is Tuesday at 2pm free?"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["intent"] == "booking"


def test_assistant_triage_intent(client, auth_headers, monkeypatch):
    def fake_run_assistant(db, message, actor=None):
        return {"intent": "triage", "reply": "Tier 1. Matches collapse/seizure criteria."}

    monkeypatch.setattr("app.api.assistant.run_assistant", fake_run_assistant)

    response = client.post(
        "/api/assistant",
        json={"message": "my dog is having a seizure"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["intent"] == "triage"


def test_assistant_requires_auth(client):
    response = client.post("/api/assistant", json={"message": "hello"})
    assert response.status_code == 401


def test_assistant_returns_503_on_failure(client, auth_headers, monkeypatch):
    def fake_run_assistant(db, message, actor=None):
        raise RuntimeError("no API key configured")

    monkeypatch.setattr("app.api.assistant.run_assistant", fake_run_assistant)

    response = client.post(
        "/api/assistant",
        json={"message": "hello"},
        headers=auth_headers,
    )
    assert response.status_code == 503

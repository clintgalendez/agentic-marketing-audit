import hashlib

import pytest
from fastapi.testclient import TestClient

from audit_agent import api
from audit_agent.graph import AuditReport

REPORT = AuditReport(overall_score=55, summary="Slow mobile site.", recommendations=[])


class FakeGraph:
    def __init__(self, error: Exception | None = None):
        self.error, self.inputs = error, None

    def invoke(self, inputs):
        self.inputs = inputs
        if self.error:
            raise self.error
        return {"report": REPORT}


@pytest.fixture
def graph(monkeypatch):
    fake = FakeGraph()
    monkeypatch.setattr(api, "get_graph", lambda: fake)
    monkeypatch.delenv("AUDIT_API_KEY", raising=False)
    return fake


@pytest.fixture
def client(graph):
    api.jobs.clear()
    return TestClient(api.app)


def start(client, **headers):
    body = {"business_name": "Acme Plumbing", "website_url": "https://acme.example"}
    return client.post("/audits", json=body, headers=headers)


def test_audit_runs_in_background_and_can_be_polled(client, graph):
    created = start(client)
    assert created.status_code == 202
    assert created.json()["status"] == "running"

    job = client.get(f"/audits/{created.json()['id']}").json()

    assert graph.inputs == {
        "business_name": "Acme Plumbing",
        "website_url": "https://acme.example/",
    }
    assert job["status"] == "done"
    assert job["report"]["overall_score"] == 55
    assert job["report_sha256"] == hashlib.sha256(REPORT.model_dump_json().encode()).hexdigest()


def test_failed_audit_is_reported_not_left_running(client, graph):
    graph.error = RuntimeError("LLM quota exceeded")

    job = client.get(f"/audits/{start(client).json()['id']}").json()

    assert job["status"] == "failed"
    assert job["error"] == "RuntimeError: LLM quota exceeded"


def test_rejects_invalid_requests(client):
    bad_url = {"business_name": "Acme", "website_url": "not a url"}
    assert client.post("/audits", json=bad_url).status_code == 422
    assert client.get("/audits/unknown").status_code == 404


def test_api_key_is_enforced_when_configured(client, monkeypatch):
    monkeypatch.setenv("AUDIT_API_KEY", "s3cret")

    assert start(client).status_code == 401
    assert start(client, **{"X-API-Key": "wrong"}).status_code == 401
    assert start(client, **{"X-API-Key": "s3cret"}).status_code == 202
    assert client.get("/health").status_code == 200  # load-balancer probes stay open

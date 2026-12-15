"""HTTP API so an internal dashboard can start audits and poll for their results.

Run with: uvicorn audit_agent.api:app
"""

import hashlib
import os
import secrets
import uuid
from functools import cache
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, HttpUrl

from audit_agent.graph import AuditReport, build_graph


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """Every audit spends LLM and API credits, so require a key when AUDIT_API_KEY is set."""
    expected = os.getenv("AUDIT_API_KEY")
    if expected and not secrets.compare_digest(x_api_key or "", expected):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key header")


app = FastAPI(title="Agentic Marketing Audit")


class AuditRequest(BaseModel):
    business_name: str = Field(min_length=2, max_length=200, examples=["Acme Plumbing, Austin TX"])
    website_url: HttpUrl


class AuditJob(BaseModel):
    id: str
    status: Literal["running", "done", "failed"]
    request: AuditRequest
    report: AuditReport | None = None
    report_sha256: str | None = Field(
        default=None, description="Content hash of the report for tamper-evident storage."
    )
    error: str | None = None


# shortcut: in-process job store, lost on restart and not shared between workers; move to
# Postgres/Redis (or a LangGraph checkpointer) before running more than one replica.
jobs: dict[str, AuditJob] = {}


@cache
def get_graph():
    return build_graph()


def run_audit(job: AuditJob) -> None:
    try:
        state = get_graph().invoke(
            {
                "business_name": job.request.business_name,
                "website_url": str(job.request.website_url),
            }
        )
    except Exception as exc:  # any agent/tool/LLM failure must not leave the job "running"
        job.status, job.error = "failed", f"{type(exc).__name__}: {exc}"
        return
    job.report = state["report"]
    job.report_sha256 = hashlib.sha256(job.report.model_dump_json().encode()).hexdigest()
    job.status = "done"


@app.post("/audits", status_code=202, dependencies=[Depends(require_api_key)])
def create_audit(request: AuditRequest, background: BackgroundTasks) -> AuditJob:
    job = AuditJob(id=uuid.uuid4().hex, status="running", request=request)
    jobs[job.id] = job
    background.add_task(run_audit, job)
    return job


@app.get("/audits/{job_id}", dependencies=[Depends(require_api_key)])
def get_audit(job_id: str) -> AuditJob:
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Audit not found")
    return jobs[job_id]


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}

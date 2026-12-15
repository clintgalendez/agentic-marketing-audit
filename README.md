# Agentic Marketing Audit

[![CI/CD](https://github.com/clintgalendez/agentic-marketing-audit/actions/workflows/ci.yml/badge.svg)](https://github.com/clintgalendez/agentic-marketing-audit/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![LangChain + LangGraph](https://img.shields.io/badge/LangChain%20%2B%20LangGraph-v1-1c3c3c)

A multi-agent LLM system that automates the **diagnostic and prescriptive phases of a marketing
audit**: autonomous agents gather live data about a business, and a strategist agent turns it
into a scored, prioritised action plan grounded in an agency's own audit playbook.

**In three sentences:** Two specialist agents run in parallel in a LangGraph workflow, each
deciding which Python tools to call (Google Places API for Business Profile data, PageSpeed
Insights, and an SSRF-safe landing-page scraper) to diagnose a business's site speed, conversion
funnel, local presence and tracking. A strategist agent then retrieves benchmarks and fixes from
a proprietary playbook indexed in a Qdrant vector database (RAG) and returns a validated,
Pydantic-typed report whose every recommendation cites its playbook source. The system is served
as a FastAPI job API for dashboard integration, tested offline with scripted fake LLMs, and
shipped as a container image by GitHub Actions.

## Architecture

```mermaid
flowchart LR
    D["Dashboard / CLI"] -->|POST /audits| API["FastAPI job API"]
    API --> START
    subgraph G["LangGraph workflow"]
        START([start]) --> SA & LA
        SA["Site auditor agent<br/>check_page_speed<br/>scrape_landing_page"] --> ST
        LA["Local presence agent<br/>get_business_profile"] --> ST
        ST["Strategist agent<br/>search_playbook"] --> R[["AuditReport<br/>(validated Pydantic)"]]
    end
    SA -.-> PSI[(PageSpeed Insights)]
    SA -.-> WEB[(Client website)]
    LA -.-> GBP[(Google Places API)]
    ST -.->|RAG| Q[(Qdrant: audit playbook)]
```

1. **Site auditor** and **local presence auditor** run concurrently. Each is a LangChain
   `create_agent` tool-calling loop: the model picks tools, reads results and decides when it is
   done. Findings merge into shared graph state.
2. The **strategist** starts only when both are finished, searches the playbook for every area it
   diagnoses, and must answer with the `AuditReport` schema (score, summary, prioritised
   recommendations with `file § section` citations).
3. The API stores the report with a SHA-256 content hash so a stored audit is tamper-evident.

## How the job requirements map to the code

| Requirement | Where it lives |
|---|---|
| Agent development (LangChain / LangGraph) | [`graph.py`](src/audit_agent/graph.py): three `create_agent` agents orchestrated by a `StateGraph` with parallel fan-out and fan-in |
| Function calling: agents executing Python tools | [`tools.py`](src/audit_agent/tools.py): `check_page_speed`, `get_business_profile` (GBP via Places API), `scrape_landing_page` |
| Vector database + RAG over a proprietary knowledge base | [`knowledge.py`](src/audit_agent/knowledge.py) + [`knowledge_base/`](knowledge_base): Markdown playbook chunked by section, embedded into Qdrant, exposed as a citation-returning retrieval tool |
| API integration (internal dashboard + third-party marketing APIs) | [`api.py`](src/audit_agent/api.py): FastAPI job API with API-key auth; Google Places API (New) and PageSpeed Insights v5 clients |
| Hands-on LLM experience | Structured output with `ToolStrategy`, grounding prompts, provider-agnostic `init_chat_model` (OpenAI by default, any LangChain provider or open-source model via one env var) |
| Python backend engineering | Typed FastAPI service, SSRF guard, fail-soft tools, offline test suite, Docker image, CI/CD |
| Web3 (bonus) | Reports carry a SHA-256 digest ready to be anchored on-chain; see the roadmap issue |

## Quickstart

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env    # add OPENAI_API_KEY and GOOGLE_API_KEY

# CLI: streams agent progress, prints a Markdown report
uv run --env-file .env audit "Acme Plumbing, Austin TX" https://acme-plumbing.example

# API: interactive docs at http://localhost:8000/docs
uv run --env-file .env uvicorn audit_agent.api:app --reload
```

```bash
curl -X POST localhost:8000/audits -H 'Content-Type: application/json' \
  -d '{"business_name": "Acme Plumbing, Austin TX", "website_url": "https://acme-plumbing.example"}'
# 202 {"id": "6f1d…", "status": "running", ...}

curl localhost:8000/audits/6f1d…
# {"status": "done", "report": {"overall_score": …, "summary": …, "recommendations": [
#    {"priority": "high", "area": "website performance", "finding": …, "action": …,
#     "source": "page-speed.md § Diagnostic rules"}, …]}, "report_sha256": "…"}
```

Or run the published image:

```bash
docker run -p 8000:8000 --env-file .env ghcr.io/clintgalendez/agentic-marketing-audit:latest
```

### Configuration

| Variable | Purpose |
|---|---|
| `AUDIT_MODEL` | Chat model for all agents, `provider:model` (default `openai:gpt-5-mini`) |
| `AUDIT_EMBEDDINGS` | Embedding model for the playbook (default `openai:text-embedding-3-small`) |
| `OPENAI_API_KEY` | Credentials for the default provider |
| `GOOGLE_API_KEY` | Google Cloud key with Places API (New) and PageSpeed Insights enabled |
| `QDRANT_URL` | Optional Qdrant server; defaults to an in-process collection |
| `AUDIT_API_KEY` | Optional; when set, `/audits` requires an `X-API-Key` header |
| `LANGSMITH_TRACING` | Optional; set with `LANGSMITH_API_KEY` to trace every agent step |

## Design decisions

- **Explicit orchestration, autonomous nodes.** An audit always runs gather, then diagnose, then
  prescribe, so those edges are fixed in the graph; autonomy lives inside each agent, which
  chooses its own tool calls. Runs stay predictable and cheaper than a supervisor re-planning
  every step.
- **Grounded, cited prescriptions.** Agency know-how lives in Markdown that non-engineers can
  edit; it is re-indexed at startup and the strategist must cite the section behind each fix.
- **Tools fail soft.** A missing key, a 429 or an unreachable site comes back to the agent as
  data, so the report says "unknown" instead of crashing the job or inventing numbers.
- **Untrusted URLs are fenced.** The scraper only fetches public http(s) hosts and re-checks
  every redirect hop, blocking internal services and cloud metadata endpoints. Google API keys
  travel in headers, never in URLs that could leak into logs or LLM context.
- **Tested without an LLM bill.** Tests drive the real graph with scripted fake chat models and
  mocked HTTP, proving the tool loop, parallel fan-in, RAG citations, structured output and the
  API in a few seconds with no keys.

## Project layout

```
src/audit_agent/
  tools.py       function-calling tools + SSRF guard
  knowledge.py   RAG: playbook -> Qdrant -> search_playbook tool
  graph.py       agents, LangGraph orchestration, AuditReport schema
  api.py         FastAPI job API
  __main__.py    `audit` CLI
knowledge_base/  sample proprietary audit playbook (Markdown)
tests/           offline tests: fake LLMs, mocked HTTP
```

## Development

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

Every pull request runs lint, tests and a Docker build with a `/health` smoke test. Merges to
`main` also publish the image to GitHub Container Registry.

## Roadmap

Tracked in [issues](https://github.com/clintgalendez/agentic-marketing-audit/issues): anchoring
report hashes on-chain and persisting audit jobs across restarts.

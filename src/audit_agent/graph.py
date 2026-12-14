"""Multi-agent audit workflow orchestrated with LangGraph.

    START ─┬─> site_auditor  (PageSpeed + landing-page scraper) ─┬─> strategist (RAG) ─> END
           └─> local_auditor (Google Business Profile)        ──┘

The two diagnostic specialists run in parallel; each is an autonomous tool-calling agent that
decides which tools to call. The strategist then prescribes fixes grounded in the playbook and
returns a validated, structured report.
"""

import operator
import os
from typing import Annotated, Literal, TypedDict

from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy
from langchain.chat_models import init_chat_model
from langchain.tools import BaseTool
from langchain_core.language_models import BaseChatModel
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from audit_agent.knowledge import build_playbook_tool
from audit_agent.tools import check_page_speed, get_business_profile, scrape_landing_page

DEFAULT_MODEL = "openai:gpt-5-mini"


class Recommendation(BaseModel):
    priority: Literal["high", "medium", "low"]
    area: Literal["website performance", "conversion funnel", "local presence", "tracking"]
    finding: str = Field(description="What the data shows, quoting the specific metric.")
    action: str = Field(description="The concrete fix to make.")
    source: str = Field(description="Playbook citation, e.g. 'page-speed.md § Diagnostic rules'.")


class AuditReport(BaseModel):
    """Diagnostic and prescriptive marketing audit report."""

    overall_score: int = Field(ge=0, le=100, description="Marketing health score, 0-100.")
    summary: str = Field(description="Executive summary in at most three sentences.")
    recommendations: list[Recommendation] = Field(description="Ordered by priority.")

    def to_markdown(self, business_name: str) -> str:
        rows = "\n".join(
            f"| {r.priority} | {r.area} | {r.finding} | {r.action} | {r.source} |"
            for r in self.recommendations
        )
        return (
            f"# Marketing audit: {business_name}\n\n"
            f"**Overall score: {self.overall_score}/100**\n\n{self.summary}\n\n"
            "| Priority | Area | Finding | Action | Source |\n|---|---|---|---|---|\n" + rows
        )


class AuditState(TypedDict):
    business_name: str
    website_url: str
    findings: Annotated[dict[str, str], operator.or_]  # merges parallel specialists' output
    report: AuditReport


GROUNDING = "Report only what your tools returned. If a tool errors, say so; never invent data."

SITE_AUDITOR_PROMPT = f"""You are a technical marketing auditor. Measure the website's mobile
page speed and inspect its landing page for conversion elements: calls to action, forms,
click-to-call links, mobile viewport and tracking scripts. Answer with concise bullet points
quoting the exact metrics. {GROUNDING}"""

LOCAL_AUDITOR_PROMPT = f"""You are a local SEO auditor. Look up the business's Google Business
Profile and report its rating, review count, category, hours, phone, status and website as
concise bullet points. Flag missing fields and any website that differs from the audited URL.
{GROUNDING}"""

STRATEGIST_PROMPT = """You are the lead marketing strategist. From the specialists' findings,
diagnose where the business is losing customers and prescribe fixes.
- Search the audit playbook for each area before recommending, and cite the section you used.
- Apply the playbook's priority rules; order recommendations high to low priority.
- Score overall health 0-100 weighting conversion funnel 35%, website performance 25%,
  local presence 25%, tracking 15%. Treat data a specialist could not collect as unknown and
  say so in the summary rather than penalising it."""


def build_graph(model: BaseChatModel | None = None, playbook: BaseTool | None = None):
    """Compile the audit graph. Defaults: AUDIT_MODEL env var and the Qdrant-backed playbook."""
    model = model or init_chat_model(os.getenv("AUDIT_MODEL", DEFAULT_MODEL))
    playbook = playbook or build_playbook_tool()

    def specialist(name: str, prompt: str, tools: list[BaseTool]):
        agent = create_agent(model, tools=tools, system_prompt=prompt, name=name)

        def run(state: AuditState) -> dict:
            task = f"Business: {state['business_name']}\nWebsite: {state['website_url']}"
            result = agent.invoke({"messages": [{"role": "user", "content": task}]})
            return {"findings": {name: result["messages"][-1].text}}

        return run

    strategist = create_agent(
        model,
        tools=[playbook],
        system_prompt=STRATEGIST_PROMPT,
        response_format=ToolStrategy(AuditReport),
        name="strategist",
    )

    def write_report(state: AuditState) -> dict:
        findings = "\n\n".join(f"## {k}\n{v}" for k, v in sorted(state["findings"].items()))
        task = f"Business: {state['business_name']}\nWebsite: {state['website_url']}\n\n{findings}"
        result = strategist.invoke({"messages": [{"role": "user", "content": task}]})
        return {"report": result["structured_response"]}

    site_tools = [check_page_speed, scrape_landing_page]
    graph = StateGraph(AuditState)
    graph.add_node("site_auditor", specialist("site_auditor", SITE_AUDITOR_PROMPT, site_tools))
    graph.add_node(
        "local_auditor",
        specialist("local_auditor", LOCAL_AUDITOR_PROMPT, [get_business_profile]),
    )
    graph.add_node("strategist", write_report)
    graph.add_edge(START, "site_auditor")
    graph.add_edge(START, "local_auditor")
    graph.add_edge(["site_auditor", "local_auditor"], "strategist")  # waits for both
    graph.add_edge("strategist", END)
    return graph.compile()

from collections.abc import Iterator

import httpx
from langchain.messages import AIMessage, HumanMessage, ToolCall, ToolMessage
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from audit_agent import tools
from audit_agent.graph import AuditReport, build_graph
from audit_agent.knowledge import build_playbook_tool

SITE = "https://acme.example/"


class ScriptedModel(GenericFakeChatModel):
    """Fake LLM answering each agent from its own script, picked by the agent's system prompt.

    The specialists run in parallel, so one shared response iterator would be racy.
    """

    scripts: dict[str, Iterator[AIMessage]]
    messages: Iterator = iter(())
    calls: list[tuple[str, list]] = Field(default_factory=list)

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        agent = next(marker for marker in self.scripts if marker in messages[0].content)
        self.calls.append((agent, messages))
        return ChatResult(generations=[ChatGeneration(message=next(self.scripts[agent]))])


def call(name, **args):
    return ToolCall(name=name, args=args, id=f"call_{name}")


def test_specialists_gather_data_in_parallel_and_strategist_writes_grounded_report(
    mock_http, psi_payload, monkeypatch
):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)  # local auditor must cope with no data
    mock_http[tools.PAGESPEED_URL] = lambda r: httpx.Response(200, json=psi_payload)
    mock_http[SITE] = lambda r: httpx.Response(200, html="<h1>Acme Plumbing</h1>")
    report = {
        "overall_score": 38,
        "summary": "Slow mobile site with no click-to-call; GBP data unavailable.",
        "recommendations": [
            {
                "priority": "high",
                "area": "website performance",
                "finding": "Mobile performance score 42",
                "action": "Compress hero images and defer non-critical JavaScript",
                "source": "page-speed.md § Diagnostic rules",
            }
        ],
    }
    model = ScriptedModel(
        scripts={
            "technical marketing auditor": iter(
                [
                    AIMessage(
                        "",
                        tool_calls=[  # parallel function calls in one turn
                            call("check_page_speed", url=SITE),
                            call("scrape_landing_page", url=SITE),
                        ],
                    ),
                    AIMessage("- Mobile performance score 42\n- No click-to-call link"),
                ]
            ),
            "local SEO auditor": iter(
                [
                    AIMessage("", tool_calls=[call("get_business_profile", query="Acme Austin")]),
                    AIMessage("- Google Business Profile unavailable (no API key)"),
                ]
            ),
            "lead marketing strategist": iter(
                [
                    AIMessage("", tool_calls=[call("search_playbook", query="slow mobile site")]),
                    AIMessage("", tool_calls=[call("AuditReport", **report)]),
                ]
            ),
        }
    )
    playbook = build_playbook_tool(DeterministicFakeEmbedding(size=64))

    state = build_graph(model, playbook).invoke({"business_name": "Acme", "website_url": SITE})

    assert state["report"] == AuditReport(**report)
    assert set(state["findings"]) == {"site_auditor", "local_auditor"}
    by_agent = {}
    for agent, messages in model.calls:
        by_agent.setdefault(agent, []).append(messages)
    # Tool results were fed back to the specialists.
    site_tool_results = [
        m for m in by_agent["technical marketing auditor"][1] if isinstance(m, ToolMessage)
    ]
    assert '"performance_score": 42' in site_tool_results[0].text
    assert "GOOGLE_API_KEY" in by_agent["local SEO auditor"][1][-1].text
    # The strategist saw both specialists' findings, then the playbook excerpts.
    brief = next(m for m in by_agent["lead marketing strategist"][0] if isinstance(m, HumanMessage))
    assert "Mobile performance score 42" in brief.text
    assert "Google Business Profile unavailable" in brief.text
    assert by_agent["lead marketing strategist"][1][-1].text.startswith("[")

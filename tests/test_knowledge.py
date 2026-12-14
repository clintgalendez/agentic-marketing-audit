from langchain_core.embeddings import DeterministicFakeEmbedding

from audit_agent.knowledge import build_playbook_tool, load_playbook


def test_playbook_is_chunked_by_section_with_citations():
    chunks = load_playbook()

    assert {c.metadata["source"] for c in chunks} == {
        "conversion-funnel.md",
        "google-business-profile.md",
        "page-speed.md",
        "tracking-and-attribution.md",
    }
    assert all(c.metadata.get("section") for c in chunks)


def test_search_returns_the_matching_section_with_its_citation():
    rules = next(
        c
        for c in load_playbook()
        if (c.metadata["source"], c.metadata["section"]) == ("page-speed.md", "Diagnostic rules")
    )
    # Deterministic fake embeddings: identical text -> identical vector -> top hit.
    search = build_playbook_tool(DeterministicFakeEmbedding(size=64), k=1)

    result = search.invoke({"query": rules.page_content})

    assert result == f"[page-speed.md § Diagnostic rules]\n{rules.page_content}"

"""RAG over the agency's proprietary audit playbook, stored in a Qdrant vector database."""

import os
from pathlib import Path

from langchain.embeddings import init_embeddings
from langchain.tools import BaseTool, tool
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_qdrant import QdrantVectorStore
from langchain_text_splitters import MarkdownHeaderTextSplitter

KB_DIR = Path(__file__).resolve().parents[2] / "knowledge_base"


def load_playbook(kb_dir: Path = KB_DIR) -> list[Document]:
    """Split each Markdown playbook into one chunk per `##` section, keeping its citation."""
    splitter = MarkdownHeaderTextSplitter([("#", "title"), ("##", "section")])
    chunks = []
    for path in sorted(kb_dir.glob("*.md")):
        for chunk in splitter.split_text(path.read_text()):
            chunk.metadata["source"] = path.name
            chunks.append(chunk)
    return chunks


def build_playbook_tool(embeddings: Embeddings | None = None, k: int = 4) -> BaseTool:
    """Index the playbook and expose semantic search over it as an agent tool.

    Uses an in-process Qdrant collection by default, or a Qdrant server when QDRANT_URL is set.
    """
    embeddings = embeddings or init_embeddings(
        os.getenv("AUDIT_EMBEDDINGS", "openai:text-embedding-3-small")
    )
    qdrant_url = os.getenv("QDRANT_URL")
    store = QdrantVectorStore.from_documents(
        load_playbook(),
        embeddings,
        collection_name="audit_playbook",
        force_recreate=True,  # re-index on startup so playbook edits are picked up
        **({"url": qdrant_url} if qdrant_url else {"location": ":memory:"}),
    )

    @tool
    def search_playbook(query: str) -> str:
        """Search the audit playbook for benchmarks, diagnostic rules and recommended fixes.

        Each result starts with a [file § section] citation to quote in recommendations.
        """
        hits = store.similarity_search(query, k=k)
        return "\n\n---\n\n".join(
            f"[{doc.metadata['source']} § {doc.metadata.get('section', 'Overview')}]\n"
            f"{doc.page_content}"
            for doc in hits
        )

    return search_playbook

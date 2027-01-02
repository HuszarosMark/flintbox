"""knowledge_search: retrieval from the user's RAG knowledge bases."""
from __future__ import annotations

from . import ToolContext, ToolError, tool


@tool("knowledge_search", "Search the user's knowledge bases (indexed documents, PDFs, notes, code) and return the "
      "most relevant excerpts with their sources. Use for questions about the user's own documents. Searches the "
      "knowledge bases attached to this session (or all of them if none are attached / collection='*').",
      {"properties": {"query": {"type": "string", "description": "what to look for; use specific keywords"},
                      "collection": {"type": "string", "description": "knowledge base id (optional)"},
                      "k": {"type": "integer", "description": "number of excerpts (default 6, max 15)"}},
       "required": ["query"]}, toolset="knowledge")
async def knowledge_search(ctx: ToolContext, query: str, collection: str = "", k: int = 6):
    from .. import rag
    all_c = rag.list_collections()
    if not all_c:
        raise ToolError("No knowledge bases exist yet. The user can create one on the 'Knowledge bases' page.")
    if collection and collection != "*":
        ids = [c["id"] for c in all_c if collection in (c["id"], c["name"])]
        if not ids:
            raise ToolError(f"Unknown knowledge base '{collection}'. Available: " +
                            ", ".join(f"{c['id']} ({c['name']})" for c in all_c))
    elif collection == "*":
        ids = None
    else:
        meta = ctx.agent.root.meta() if hasattr(ctx.agent, "root") else {}
        ids = meta.get("collections") or None
        if ids is None and meta.get("app") == "rag":
            return "No knowledge base is selected for this conversation. The user can choose one above the input box."
    # a small context has no room for many long results: with 16k tokens three of them would already fill it
    room = max(3000, min(14000, ctx.agent.llm().context_length // 2))
    hits = await rag.search(query, ids, k=max(1, min(int(k or 6), 15)), room=room)
    if not hits:
        return "No matching excerpts. Try different keywords, or collection='*' to search everything."
    if hasattr(ctx.agent, "read_from_web"):
        ctx.agent.read_from_web(hits)
    return rag.format_hits(hits, room, ctx.agent.excerpts() if hasattr(ctx.agent, "excerpts") else None)

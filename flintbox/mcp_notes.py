"""What the model is told about an MCP tool: long descriptions shortened with a way to read the rest, and notes for
programs whose rules a model must know before its first call."""
from __future__ import annotations

import re

WHOLE = 5000  # a description up to this many characters is sent as it is, with every request
LIMIT = 3000  # a longer one is shortened to this; the rest is read with mcp_tool_help
PART = 8000   # characters mcp_tool_help returns at once

# Fusion's own description is 30,000 characters long and says this far down.
NOTES = {
    "fusion_mcp_execute": """RULES FOR SCRIPTS (featureType "script", object {"script": "<Python>"}):
- Define exactly `def run(_context: str):`. Import adsk.core and adsk.fusion.
- No try/except around the work and no ui.messageBox or ui.inputBox: a dialog blocks Fusion until the user clicks it, and you never see the error. An exception comes back to you as the tool's error; print() comes back as its output.
- Before using an API name you are not sure of, look it up with fusion_mcp_read, queryType "apiDocumentation". Do not guess enum names.
- New design: app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType). Open design: adsk.fusion.Design.cast(app.activeProduct).
- API lengths are in centimetres and angles in radians, whatever the document shows.
- After an error, read it and change the script; do not send the same one again. Build in small steps and check each with a screenshot.
""",
}
_DIALOG = re.compile(r"\.\s*(messageBox|inputBox)\s*\(")
_HEAD = re.compile(r"^(?:=+ *(?P<a>[^=\n]+?) *=+|#+ +(?P<b>.+?)|(?P<c>[A-Za-z][\w /:=-]{1,50}):)[ \t]*$", re.M)


def sections(text: str) -> list[tuple[str, int]]:
    """Headings at the start of a line (`=== NAME ===`, `# Name`, `name:`) and where they begin."""
    return [((m["a"] or m["b"] or m["c"]).strip(), m.start()) for m in _HEAD.finditer(text)]


def describe(tool: str, full_name: str, text: str) -> tuple[str, str]:
    """(the server's description as the model gets it, the full text when that one is shortened)"""
    if len(text) <= WHOLE:
        return text, ""
    names = list(dict.fromkeys(n for n, _ in sections(text)))[:30]
    more = (f'\n[Shortened: {len(text)} characters in all. Before using a part that is not described here, call mcp_tool_help '
            f'with tool "{full_name}"' + (f" and one of these sections: {', '.join(names)}" if names else "") + ".]")
    room = max(600, LIMIT - len(NOTES.get(tool, "")) - len(more))
    cut = max(text.rfind("\n", room // 2, room), 0) or max(text.rfind(" ", room // 2, room), 0) or room
    return text[:cut] + more, text


def read(text: str, section: str = "", offset: int = 0) -> str:
    offset = max(0, int(offset or 0))
    if section:
        heads = sections(text)
        i = next((i for i, (n, _) in enumerate(heads) if n.lower() == section.strip().strip("=:# ").lower()), None)
        if i is None:
            return f"No section {section!r}. Sections: {', '.join(dict.fromkeys(n for n, _ in heads)) or 'none'}"
        text = text[heads[i][1]:heads[i + 1][1] if i + 1 < len(heads) else None].strip()
    part = text[offset:offset + PART]
    left = len(text) - offset - len(part)
    return (part or "(nothing after this)") + (f"\n[{left} more characters: call again with offset {offset + len(part)}]" if left > 0 else "")


def refuse(tool: str, args: dict) -> str:
    """Why a call is sent back to the model instead of the program ('' when it is not)."""
    if tool == "fusion_mcp_execute" and isinstance(args.get("object"), dict) and \
            (m := _DIALOG.search(str(args["object"].get("script") or ""))):
        return (f"Not run: the script opens a dialog ({m.group(1)}), which blocks Fusion until the user clicks it and hides "
                "the error from you. Remove it and the try/except around the work; let exceptions through and report with print().")
    return ""

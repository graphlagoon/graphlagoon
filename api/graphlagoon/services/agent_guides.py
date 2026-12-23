"""Agent guides: how to write label templates, looks and icons, cluster
programs, custom metrics, right-click actions and enrichments.

The markdown in ``graphlagoon/mcp/guides/`` is generated from the frontend's
"Ask an AI" prompts (``frontend/src/utils/agentGuides.ts``; ``npm run
agent-guides``), so a person's prompt and an agent's guide say the same thing.
Served by ``GET /api/org/agent-guides[/{topic}]``, the MCP ``get_guide`` tool
and the ``guide://{topic}`` resources.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

GUIDES_DIR = Path(__file__).resolve().parent.parent / "mcp" / "guides"


@lru_cache(maxsize=1)
def list_guides() -> list[dict]:
    """``[{topic, title, summary}]``, in the order the guides were written."""
    path = GUIDES_DIR / "index.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def get_guide(topic: str) -> Optional[dict]:
    """``{topic, title, summary, markdown}``, or None for an unknown topic."""
    entry = next((g for g in list_guides() if g["topic"] == topic), None)
    if entry is None:
        return None
    return {**entry, "markdown": (GUIDES_DIR / f"{topic}.md").read_text(encoding="utf-8")}

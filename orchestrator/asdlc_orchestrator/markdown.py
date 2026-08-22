"""Feature requests as markdown files (requests/*.md): YAML front-matter + body.

    ---
    title: Add power and sqrt
    project: sample-project
    constraints: [no new dependencies]
    out_of_scope: [a CLI]
    acceptance_hints:
      - power(2, 10) == 1024
    ---
    Markdown body = the description.
"""

from __future__ import annotations

import re

import yaml

from .models import FeatureRequest

_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.S)


def _as_list(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return [s.strip() for s in v.splitlines() if s.strip()]
    return [str(x).strip() for x in v if str(x).strip()]


def parse_feature_markdown(text: str, source_ref: str | None = None, source: str = "file") -> FeatureRequest:
    meta: dict = {}
    body = text
    m = _FRONT.match(text)
    if m:
        meta = yaml.safe_load(m.group(1)) or {}
        body = text[m.end():]
    title = str(meta.get("title") or "").strip()
    if not title:
        h = re.search(r"^#\s+(.+)$", body, re.M)
        if h:
            title = h.group(1).strip()
            body = body.replace(h.group(0), "", 1)
    return FeatureRequest(
        title=title,
        description=body.strip(),
        constraints=_as_list(meta.get("constraints")),
        out_of_scope=_as_list(meta.get("out_of_scope")),
        acceptance_hints=_as_list(meta.get("acceptance_hints")),
        project=str(meta.get("project") or "sample-project"),
        source=source,  # type: ignore[arg-type]
        source_ref=source_ref,
    )

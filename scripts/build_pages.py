#!/usr/bin/env python3
"""Render docs/REPORT.md into the static GitHub Pages report docs/index.html.

Uses markdown-it-py (already a transitive dependency of rich in the minimal
crewAI set) with CommonMark plus tables and strikethrough. No network access.
"""

from __future__ import annotations

from html import escape
from pathlib import Path
import re

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "docs" / "REPORT.md"
OUTPUT = ROOT / "docs" / "index.html"

TITLE = "crewAI → VektorFlow Integration Test Report"
DESCRIPTION = (
    "Offline 40-test crewAI integration suite, VektorFlow adapter and extras "
    "tests, and separate live free-tier smoke results."
)

STYLE = """
:root { --bg:#0d1117; --panel:#161b22; --border:#30363d; --text:#e6edf3; --muted:#8b949e; --accent:#58a6ff; --code:#1f2630; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--text); font:16px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif; }
a { color:var(--accent); text-decoration:none; } a:hover { text-decoration:underline; }
.topbar { position:sticky; top:0; z-index:5; display:flex; flex-wrap:wrap; gap:.75rem 1.25rem; align-items:center; padding:.7rem 1.25rem; background:rgba(13,17,23,.94); border-bottom:1px solid var(--border); backdrop-filter:blur(8px); }
.topbar strong { font-size:.95rem; } .topbar nav { display:flex; flex-wrap:wrap; gap:1rem; font-size:.9rem; }
main { max-width:980px; margin:0 auto; padding:2rem 1.25rem 4rem; }
h1 { font-size:2rem; line-height:1.2; margin:0 0 .5rem; }
h2 { margin-top:2.5rem; padding-bottom:.35rem; font-size:1.35rem; border-bottom:1px solid var(--border); }
h3 { margin-top:1.75rem; font-size:1.08rem; }
code { background:var(--code); border-radius:4px; padding:.12em .35em; font:.88em/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; }
pre { background:var(--code); border:1px solid var(--border); border-radius:8px; padding:1rem; overflow-x:auto; }
pre code { background:transparent; padding:0; }
table { width:100%; border-collapse:collapse; margin:1rem 0; display:block; overflow-x:auto; }
th,td { border:1px solid var(--border); padding:.5rem .65rem; text-align:left; vertical-align:top; }
th { background:var(--panel); } tr:nth-child(even) td { background:rgba(255,255,255,.015); }
blockquote { margin:1rem 0; padding:.5rem 1rem; border-left:3px solid var(--accent); color:var(--muted); }
hr { border:0; border-top:1px solid var(--border); margin:2rem 0; }
.badges { display:flex; flex-wrap:wrap; gap:.5rem; margin:.75rem 0 0; } .badges img { height:20px; }
.toc { background:var(--panel); border:1px solid var(--border); border-radius:8px; padding:.75rem 1rem; margin:1.5rem 0; }
.toc summary { cursor:pointer; font-weight:600; } .toc ul { margin:.5rem 0 0; padding-left:1.25rem; columns:2; }
.toc li { break-inside:avoid; }
@media (max-width:640px) { .toc ul { columns:1; } }
footer { max-width:980px; margin:0 auto; padding:1.25rem; color:var(--muted); font-size:.85rem; border-top:1px solid var(--border); }
""".strip()


def slugify(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "section"


def add_heading_ids_and_toc(html: str) -> tuple[str, str]:
    entries: list[tuple[str, str]] = []

    def replace(match: re.Match[str]) -> str:
        tag, attrs, inner = match.group(1), match.group(2), match.group(3)
        slug = slugify(inner)
        entries.append((slug, inner))
        return f'<{tag}{attrs} id="{slug}">{inner}</{tag}>'

    html = re.sub(r"<(h[23])([^>]*)>(.*?)</\1>", replace, html, flags=re.S)
    # TOC uses h2 only to stay compact.
    toc_items = "".join(
        f'<li><a href="#{slug}">{label}</a></li>'
        for slug, label in _h2_entries(html)
    )
    toc = (
        '<details class="toc" open><summary>Contents</summary>'
        f"<ul>{toc_items}</ul></details>"
        if toc_items
        else ""
    )
    return html, toc


def _h2_entries(html: str) -> list[tuple[str, str]]:
    return [
        (m.group(1), m.group(2))
        for m in re.finditer(r'<h2 id="([^"]+)">(.*?)</h2>', html, flags=re.S)
    ]


def build() -> Path:
    markdown = MarkdownIt(
        "commonmark", {"html": False, "linkify": False, "typographer": False}
    ).enable(["table", "strikethrough"])
    body = markdown.render(REPORT.read_text(encoding="utf-8"))
    body, toc = add_heading_ids_and_toc(body)
    # Drop the leading H1 from body because the template renders it with badges.
    body = re.sub(r"^<h1[^>]*>.*?</h1>\s*", "", body, count=1, flags=re.S)
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(TITLE)}</title>
<meta name="description" content="{escape(DESCRIPTION)}">
<style>
{STYLE}
</style>
</head>
<body>
<header class="topbar">
  <strong>crewAI × VektorFlow</strong>
  <nav>
    <a href="https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration">Repository</a>
    <a href="https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/blob/main/docs/REPORT.md">Markdown report</a>
    <a href="https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/actions/workflows/ci.yml">CI runs</a>
    <a href="https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/releases/tag/v1.0.0">Release v1.0.0</a>
  </nav>
</header>
<main>
<div class="badges">
  <a href="https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/actions/workflows/ci.yml"><img src="https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="https://github.com/wallacethomas538-glitch/crewai-vektorflow-integration/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="MIT License"></a>
</div>
<h1>{escape(TITLE)}</h1>
{toc}
{body}
</main>
<footer>
Generated from <code>docs/REPORT.md</code> by <code>scripts/build_pages.py</code>.
No paid services are used by this report or its CI.
</footer>
</body>
</html>
"""
    OUTPUT.write_text(html, encoding="utf-8")
    return OUTPUT


if __name__ == "__main__":
    out = build()
    print(f"wrote {out} ({out.stat().st_size} bytes)")

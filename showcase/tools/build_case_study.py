"""Render README.md + docs/*.md into case-study/index.html (one page, sidebar nav).

Run from anywhere:  python tools/build_case_study.py
Edit the Markdown, re-run; the HTML is generated, never hand-edited.
"""
import posixpath
import re
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = "case-study"
# (source file, section id, nav label)
SECTIONS = [
    ("README.md", "overview", "Overview"),
    ("docs/stack.md", "stack", "Stack + infrastructure"),
    ("docs/architecture.md", "architecture", "Architecture"),
    ("docs/engineering.md", "engineering", "Engineering"),
    ("docs/decisions.md", "decisions", "Decisions"),
    ("docs/usage.md", "usage", "Usage"),
    ("docs/code-tour.md", "code-tour", "Code tour"),
    ("docs/team.md", "team", "Team"),
    ("docs/retro.md", "retro", "Retrospective"),
]
MD_TO_SECTION = {src: sid for src, sid, _ in SECTIONS}
MERMAID = re.compile(r'<pre><code class="language-mermaid">.*?</code></pre>', re.S)
ATTR = re.compile(r'(href|src)="([^"#][^"]*?)(#[^"]*)?"')


def fix_link(src_file: str, target: str, frag: str | None) -> str:
    """Rewrite a link from a Markdown file so it works from case-study/index.html."""
    if re.match(r"^[a-z]+:", target):  # http:, mailto: ...
        return target + (frag or "")
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(src_file), target))
    if resolved in MD_TO_SECTION:  # another doc: jump within this page
        return frag or "#" + MD_TO_SECTION[resolved]
    return posixpath.relpath(resolved, OUT_DIR) + (frag or "")


def render(src_file: str, sid: str) -> str:
    text = (ROOT / src_file).read_text(encoding="utf-8")
    html = markdown.markdown(text, extensions=["fenced_code", "tables", "toc"])
    html = MERMAID.sub(
        '<div class="embed"><img src="../architecture/excalidraw/deployment.svg" alt="Deployment diagram" style="border:0;background:none">'
        '',
        html,
    )
    html = ATTR.sub(lambda m: f'{m[1]}="{fix_link(src_file, m[2], m[3])}"', html)
    return f'<section class="doc" id="{sid}">{html}</section>'


def build() -> str:
    nav = "".join(f'<a href="#{sid}">{label}</a>' for _, sid, label in SECTIONS)
    body = "\n".join(render(src, sid) for src, sid, _ in SECTIONS)
    template = (ROOT / "tools" / "case_study_template.html").read_text(encoding="utf-8")
    return template.replace("{{NAV}}", nav).replace("{{BODY}}", body)


def check(html: str) -> None:
    assert ".md\"" not in html and ".md#" not in html, "a link still points at a .md file"
    assert "language-mermaid" not in html, "mermaid block was not replaced"
    for _, sid, _ in SECTIONS:
        assert f'id="{sid}"' in html, f"missing section {sid}"
    assert fix_link("README.md", "docs/usage.md", None) == "#usage"
    assert fix_link("docs/stack.md", "decisions.md", "#x") == "#x"
    assert fix_link("README.md", "media/a.png", None) == "../media/a.png"
    assert fix_link("docs/usage.md", "stats.json", None) == "../docs/stats.json"


if __name__ == "__main__":
    out = build()
    check(out)
    (ROOT / OUT_DIR).mkdir(exist_ok=True)
    (ROOT / OUT_DIR / "index.html").write_text(out, encoding="utf-8")
    print(f"wrote {OUT_DIR}/index.html ({len(out):,} bytes)")

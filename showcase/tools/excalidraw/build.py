"""Build the architecture-page and case-study diagrams as Excalidraw files + SVGs.

    python tools/excalidraw/build.py

Writes architecture/excalidraw/<name>.excalidraw (open at excalidraw.com to edit)
and <name>.svg (font embedded, works offline). Needs Node, Chrome and
playwright-core (set PLAYWRIGHT_CORE if it isn't the global @playwright/cli copy).
Rendering uses @excalidraw/excalidraw from esm.sh, so the build needs network.
"""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "architecture" / "excalidraw"
SPEC_OUT = ROOT / "media" / "diagrams"  # docs/architecture.md
W, H = 200, 84  # default box

# Togi palette (landing page + extension tokens)
INK, INK2, MUTED = "#1D1A16", "#5B544A", "#7A7266"
FILL = {
    "togi": "#ECE6FF",      # Togi surfaces and core logic
    "svc": "#FBF8F2",       # services on the droplet
    "data": "#fdf0c4",      # stores and queues
    "ext": "#ffffff",       # third parties
    "gate": "#fee2e2",      # filters, gates, failures
    "ok": "#dcfce7",        # success
}


def box(id, x, y, text, kind="svc", w=W, h=H, shape="rectangle", dashed=False):
    return {"type": shape, "id": id, "x": x, "y": y, "width": w, "height": h,
            "backgroundColor": FILL[kind], "fillStyle": "solid", "strokeColor": INK if kind != "ext" else MUTED,
            "strokeWidth": 2, "roughness": 1, "roundness": {"type": 3} if shape == "rectangle" else None,
            "strokeStyle": "dashed" if dashed else "solid",
            "label": {"text": text, "fontSize": 18, "strokeColor": INK}}


def text(x, y, s, size=20, color=MUTED):
    return {"type": "text", "x": x, "y": y, "text": s, "fontSize": size, "strokeColor": color}


def frame(x, y, w, h, label):
    return [{"type": "rectangle", "x": x, "y": y, "width": w, "height": h, "strokeColor": MUTED,
             "backgroundColor": "transparent", "strokeStyle": "dashed", "strokeWidth": 1, "roughness": 1,
             "roundness": {"type": 3}}, text(x + 16, y + 12, label, 18)]


def edge(boxes, a, b, label=None, dashed=False, sides=(None, None)):
    """Straight arrow between box edges. Each end picks left/right ("h") or top/bottom ("v");
    by default from the dominant direction."""
    A, B = boxes[a], boxes[b]
    ax, ay, bx, by = A["x"] + A["width"] / 2, A["y"] + A["height"] / 2, B["x"] + B["width"] / 2, B["y"] + B["height"] / 2
    dx, dy = bx - ax, by - ay
    auto = "h" if abs(dx) * A["height"] >= abs(dy) * A["width"] else "v"
    def port(cx, cy, bw, bh, side, sign):
        return (cx + sign * (bw / 2 if dx > 0 else -bw / 2), cy) if side == "h" else (cx, cy + sign * (bh / 2 if dy > 0 else -bh / 2))
    sx, sy = port(ax, ay, A["width"], A["height"], sides[0] or auto, 1)
    ex, ey = port(bx, by, B["width"], B["height"], sides[1] or auto, -1)
    e = {"type": "arrow", "x": sx, "y": sy, "width": ex - sx, "height": ey - sy,
         "points": [[0, 0], [ex - sx, ey - sy]], "strokeColor": INK2, "strokeWidth": 2, "roughness": 1,
         "strokeStyle": "dashed" if dashed else "solid", "endArrowhead": "arrow",
         "start": {"id": a}, "end": {"id": b}}
    if label:
        e["label"] = {"text": label, "fontSize": 16, "strokeColor": INK2}
    return e


def diagram(nodes, edges, extra=()):
    by_id = {n["id"]: n for n in nodes}
    return list(extra) + nodes + [edge(by_id, *e[:2], **(e[2] if len(e) > 2 else {})) for e in edges]


DIAGRAMS = {
    "deployment": diagram(
        [box("ext", 0, 120, "Chrome extension\nGmail sidebar", "togi"),
         box("web", 0, 320, "Dashboard\nReact 18, Vite", "togi"),
         box("nginx", 320, 220, "nginx\nTLS, rate limits", "gate"),
         box("api", 620, 220, "API\nFastAPI + Socket.IO"),
         box("beat", 920, 30, "celery-beat\nscan schedule"),
         box("redis", 920, 220, "Redis 7\nbroker, pub/sub", "data"),
         box("pg", 920, 410, "PostgreSQL 14\nAlembic schema", "data"),
         box("workers", 1220, 220, "Celery workers\nfan-out, detect", "togi"),
         box("gmail", 1540, 110, "Gmail + Calendar\nread-only OAuth", "ext"),
         box("gemini", 1540, 330, "Gemini 2.5 Flash\n8 logged call sites", "ext"),
         box("gha", 620, 600, "GitHub Actions\nCI, deploy", "ext")],
        [("ext", "nginx", {"label": "HTTPS /api"}), ("web", "nginx", {"label": "HTTPS"}),
         ("nginx", "api", {"label": "proxy"}), ("api", "redis", {"label": "pub/sub"}),
         ("beat", "redis", {"label": "schedule"}), ("redis", "workers", {"label": "tasks"}),
         ("api", "pg", {"label": "SQL"}), ("workers", "pg", {"label": "write"}),
         ("workers", "gmail", {"label": "read mail"}), ("workers", "gemini", {"label": "detect"}),
         ("gha", "api", {"label": "deploy", "dashed": True})],
        frame(280, -30, 1180, 560, "One DigitalOcean droplet: Docker Compose, 1 vCPU, 2 GB")),

    "detection": diagram(
        [box("gmail", 0, 80, "Gmail\ninbox + sent", "ext"),
         box("calendar", 0, 280, "Calendar\nmeetings", "ext"),
         box("killf", 320, 180, "Kill filter\nrules, no LLM", "gate"),
         box("dropped", 320, 380, "Dropped (31%)\nbots, newsletters", "ext", dashed=True),
         box("detect", 640, 180, "Gemini\nthree-gate test", "togi"),
         box("identity", 640, 380, "Identity\naliases, org chart", "data"),
         box("post", 960, 60, "Post-processor\ncompose, dedup", "togi"),
         box("gates", 960, 300, "WOO gates A/B/C\nowner? dependent?", "gate"),
         box("store", 1280, 180, "Commitments\none record + events", "data"),
         box("ext", 1280, 380, "Gmail sidebar\nand dashboard", "togi")],
        [("gmail", "killf", {"label": "new mail"}), ("calendar", "killf", {"label": "events"}),
         ("killf", "dropped", {"label": "noise", "dashed": True}), ("killf", "detect", {"label": "passed"}),
         ("identity", "detect", {"label": "who is 'I'"}), ("detect", "post", {"label": "your promises"}),
         ("detect", "gates", {"label": "their promises"}), ("post", "store", {"label": "cards"}),
         ("gates", "store", {"label": "shown or hidden"}), ("store", "ext", {"label": "live push"})],
        [text(40, 10, "Sources"), text(360, 10, "L1: filter"), text(680, 10, "L2: detect"),
         text(1000, 10, "L3: refine"), text(1330, 10, "Deliver")]),

    "lifecycle": diagram(
        [box("detected", 0, 40, "Detected\nGemini, 3 gates", "togi"),
         box("gate", 300, 22, "Yours or\nwaiting on?", "gate", w=200, h=120, shape="diamond"),
         box("suggested", 600, 40, "Suggested\ncard in Gmail", "togi"),
         box("accepted", 900, 40, "Accepted\non your list", "togi"),
         box("completed", 1200, 40, "Completed\nfrom your email", "ok"),
         box("hidden", 300, 270, "Hidden by gate\nrestorable", "gate", dashed=True),
         box("dismissed", 600, 270, "Dismissed\nreason = label", "gate"),
         box("confirm", 900, 270, "Confirm prompt\nmedium match", "data")],
        [("detected", "gate"), ("gate", "suggested", {"label": "yes"}),
         ("suggested", "accepted", {"label": "accept"}), ("accepted", "completed", {"label": ">= 0.85"}),
         ("gate", "hidden", {"label": "not yours", "dashed": True}), ("suggested", "dismissed", {"label": "dismiss"}),
         ("accepted", "confirm", {"label": "0.65 to 0.85"}), ("confirm", "completed", {"label": "yes", "sides": ("h", "v")})],
        [text(900, 400, "Below 0.65: logged for evals, no action", 18)]),

    "llm-change": diagram(
        [box("edit", 0, 60, "Prompt edit\nnew version string", "togi"),
         box("pr", 300, 60, "PR + CI\nruff, pytest replay"),
         box("runners", 600, 60, "Gate runners\nmust be 100%", "gate"),
         box("golden", 900, 60, "Golden set\n>= baseline", "gate"),
         box("dark", 1200, 60, "Deploy dark\nflag off, logged", "data"),
         box("live", 1500, 60, "Flag on\nkill switch ready", "ok"),
         box("fail", 730, 300, "Back to the prompt\nadd a worked example", "gate", w=240, dashed=True)],
        [("edit", "pr", {"label": "push"}), ("pr", "runners", {"label": "green"}),
         ("runners", "golden"), ("golden", "dark", {"label": "pass"}), ("dark", "live"),
         ("runners", "fail", {"label": "fails", "dashed": True}), ("golden", "fail", {"label": "regresses", "dashed": True}),
         ("fail", "edit", {"label": "fix and retry", "dashed": True, "sides": ("h", "v")})],
        [text(40, 0, "Engineer + CI"), text(660, 0, "Eval gates (real Gemini)"), text(1300, 0, "Production")]),
}

# ---------- case-study diagrams (docs/architecture.md), simplified from the draw.io specs ----------
SPEC = {
    "01-system-overview": diagram(
        [box("gmail", 0, 60, "Gmail", "ext"), box("cal", 0, 180, "Calendar", "ext"),
         box("later", 0, 300, "Later: Slack,\nCRM, Meet notes", "ext", dashed=True),
         box("detect", 320, 180, "Detect\npromises in mail", "togi"),
         box("ctx", 620, 180, "Contextualize\ndeal, people, history", "togi"),
         box("prio", 920, 180, "Prioritize\nwhat matters today", "togi"),
         box("store", 600, 400, "Postgres\ncommitments + event log", "data", w=240),
         box("side", 1240, 90, "Gmail sidebar\nmain surface"), box("dash", 1240, 270, "Dashboard\nFocus, Awaiting, All"),
         box("kit", 1220, 450, "Kit agents (roadmap)\ndraft, follow up", "ext", w=240, dashed=True)],
        [("gmail", "detect"), ("cal", "detect"), ("later", "detect", {"dashed": True}),
         ("detect", "ctx"), ("ctx", "prio"), ("ctx", "store", {"label": "reads, writes"}),
         ("prio", "side"), ("prio", "dash"), ("dash", "kit", {"label": "hand off", "dashed": True})],
        frame(290, 120, 880, 420, "Togi backend")
        + [text(320, 580, "Every change is an event. High confidence acts with undo, medium asks, low stays quiet.", 18)]),

    "02-commitment-detection-pipeline": diagram(
        [box("mail", 0, 160, "New email", "ext"),
         box("l1", 300, 160, "L1: kill filter\n6 rules, no LLM", "gate"),
         box("drop", 300, 360, "Discarded\nnewsletters, bots", "ext", dashed=True),
         box("action", 640, 60, "Action\nsomething to do?", "togi"),
         box("actor", 640, 160, "Actor\nwho does it?", "togi"),
         box("time", 640, 260, "Time\nby when?", "togi"),
         box("l3", 980, 160, "L3: post-process\nmerge, dedup, filter", "svc"),
         box("out", 1280, 160, "New commitment\nstatus: proposed", "ok")],
        [("mail", "l1"), ("l1", "drop", {"label": "noise", "dashed": True}), ("l1", "actor", {"label": "passed"}),
         ("actor", "l3", {"label": "all 3 pass"}), ("l3", "out")],
        frame(610, 10, 260, 370, "L2: Gemini, three gates")
        + [text(610, 400, "FYI or CC-only mail is overridden", 18)]),

    "03-data-model": diagram(
        [box("account", 0, 40, "Account\ncustomer, partner", "svc"),
         box("context", 320, 40, "Context\ndeal or project", "svc"),
         box("person", 0, 300, "Person\nall their emails, IDs", "svc"),
         box("commit", 640, 150, "Commitment\none ID for life\nstatus, due, priority", "togi", w=240, h=110),
         box("events", 1000, 40, "Event log\nappend-only", "data"),
         box("woo", 1000, 300, "Waiting-on record\nwho owes you what", "data")],
        [("account", "context", {"label": "has"}), ("context", "commit", {"label": "groups"}),
         ("person", "commit", {"label": "owns or owes"}), ("commit", "events", {"label": "every change"}),
         ("commit", "woo", {"label": "received"})]),

    "04-completion-detection": diagram(
        [box("open", 0, 180, "Open commitment", "togi"),
         box("ch1", 320, 30, "Ch1: you mark it done"), box("ch2", 320, 180, "Ch2: your sent mail\nto the counterparty"),
         box("ch3", 320, 330, "Ch3: their reply\n\"got it, thanks\""),
         box("clf", 640, 255, "Match classifier\nconfidence + coverage", "togi"),
         box("done", 980, 30, "Closed\nundo for 24h", "ok"),
         box("ask", 980, 255, "Confirm prompt\n0.65 to 0.85, or partial", "data", w=250),
         box("log", 980, 430, "Logged only\nbelow 0.65", "ext", dashed=True)],
        [("open", "ch1", {"sides": ("v", "h")}), ("open", "ch2"), ("open", "ch3", {"sides": ("v", "h")}), ("ch1", "done", {"label": "always"}),
         ("ch2", "clf"), ("ch3", "clf"), ("clf", "done", {"label": ">= 0.85, full"}), ("clf", "ask"),
         ("clf", "log", {"dashed": True})]),

    "05-counterparty-woo-pipeline": diagram(
        [box("in", 0, 120, "Reply on an\nactive thread", "ext"),
         box("a", 300, 120, "Gate A\nare you responsible?", "gate"),
         box("b", 600, 120, "Gate B\nare you waiting on it?", "gate"),
         box("c", 900, 120, "Gate C\ndo you own it?", "gate"),
         box("card", 1200, 120, "Awaiting card\nwho, what, by when", "togi"),
         box("hidden", 600, 340, "Hidden, not deleted\nrestorable", "ext", dashed=True),
         box("fade", 1200, 340, "Fades after 14 days\nwithout engagement", "ext", dashed=True)],
        [("in", "a"), ("a", "b", {"label": "yes"}), ("b", "c", {"label": "yes"}), ("c", "card", {"label": "yes"}),
         ("a", "hidden", {"label": "no", "dashed": True}), ("b", "hidden", {"label": "no", "dashed": True}),
         ("c", "hidden", {"label": "no", "dashed": True}), ("card", "fade", {"dashed": True})]),

    "06-prioritization-engine": diagram(
        [box("trig", 0, 120, "Material change\nnew mail, deal moves", "ext"),
         box("ctx", 300, 120, "Context\nassembly", "togi"),
         box("llm", 600, 110, "Gemini, two questions\npenalty if ignored (55%)\nreturn if done (45%)", "togi", w=260, h=104),
         box("cache", 960, 120, "Score 10 to 100\ncached", "data"),
         box("decay", 1260, 120, "Deadline decay\nat render time"),
         box("manual", 960, 330, "Manual override\nwins until next change", "ext", dashed=True)],
        [("trig", "ctx"), ("ctx", "llm"), ("llm", "cache"), ("cache", "decay"), ("manual", "cache", {"dashed": True})],
        [text(0, 300, "Turned off in July 2026:\nusers ordered their day by hand", 18)]),

    "07-context-assembly-kit": diagram(
        [box("c", 0, 180, "Commitment\nto execute", "togi"),
         box("asm", 300, 180, "Context assembly\ndeal, history, capacity", "togi"),
         box("brief", 600, 180, "Briefing\nwhat good looks like"),
         box("triage", 900, 160, "Who should\ndo it?", "gate", w=200, h=120, shape="diamond"),
         box("user", 1200, 20, "You\nwith the briefing"),
         box("mate", 1200, 180, "A teammate", "ext", dashed=True),
         box("agent", 1200, 340, "Kit agent\ndraft, follow up, CRM", "ext", dashed=True),
         box("ok", 1200, 520, "You approve\nnothing sends silently", "gate")],
        [("c", "asm"), ("asm", "brief"), ("brief", "triage"), ("triage", "user"), ("triage", "mate"),
         ("triage", "agent"), ("agent", "ok")],
        [text(0, 420, "Roadmap. Only the briefing path shipped.", 18)]),
}

PAGE = """<!doctype html><meta charset="utf-8"><body>
<script>window.EXCALIDRAW_ASSET_PATH="https://esm.sh/@excalidraw/excalidraw@0.18.0/dist/prod/";</script>
<script type="module">
const m = await import("https://esm.sh/@excalidraw/excalidraw@0.18.0?bundle");
const specs = __SPECS__, out = {};
const appState = {exportBackground: false, viewBackgroundColor: "transparent", exportPadding: 24};
for (const [name, skel] of Object.entries(specs)) {
  const elements = m.convertToExcalidrawElements(skel, {regenerateIds: false});
  const svg = await m.exportToSvg({elements, appState, files: null});
  out[name] = {svg: svg.outerHTML, json: m.serializeAsJSON(elements, appState, {}, "local")};
}
window.RESULT = out;
</script>"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    page = OUT / "_render.html"
    page.write_text(PAGE.replace("__SPECS__", json.dumps({**DIAGRAMS, **SPEC})), encoding="utf-8")
    try:
        res = subprocess.run(["node", str(Path(__file__).with_name("render.cjs")), str(page)],
                             capture_output=True, text=True, encoding="utf-8", check=True)
    finally:
        page.unlink(missing_ok=True)
    result = json.loads(res.stdout)
    for name, r in result.items():
        out = SPEC_OUT if name in SPEC else OUT
        (out / f"{name}.svg").write_text(r["svg"], encoding="utf-8")
        (out / f"{name}.excalidraw").write_text(r["json"], encoding="utf-8")
        assert "@font-face" in r["svg"], f"{name}: font not embedded"
        print(f"wrote {name}.svg ({len(r['svg']):,} bytes) + .excalidraw")


if __name__ == "__main__":
    main()

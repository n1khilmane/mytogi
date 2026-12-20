<p align="center">
  <img src="showcase/media/togi-logo.png" width="64" alt="Togi logo">
</p>

<h1 align="center">Togi</h1>

<p align="center">
  <b>Every promise you make in email, kept.</b><br>
  An AI follow-up tracker that lived inside Gmail. Two engineers built it and ran it for 11 months, then shut it down.
</p>

<p align="center">
  <a href="https://nikhilmane.com/mytogi/"><b>Home page</b></a> &nbsp;&nbsp;
  <a href="https://nikhilmane.com/mytogi/demo/">Play the demo</a> &nbsp;&nbsp;
  <a href="https://nikhilmane.com/mytogi/architecture/">Architecture</a> &nbsp;&nbsp;
  <a href="https://nikhilmane.com/mytogi/case-study/">Case study</a> &nbsp;&nbsp;
  <a href="showcase/media/demo.mp4">Video (MP4)</a>
</p>

<p align="center">
  <a href="https://nikhilmane.com/mytogi/demo/">
    <img src="showcase/media/demo.gif" width="100%" alt="Demo: an email arrives, Togi finds two promises, they appear in the Gmail sidebar and the dashboard, and Togi closes them when the replies go out">
  </a>
</p>

<p align="center"><sub>One email, start to finish, in under a minute. Download the repo and open <code>showcase/demo/index.html</code> to play it yourself: pause it, step back, or jump to any step.</sub></p>

---

## The problem

Salespeople lose deals through small broken promises: *"I'll send the pricing sheet Friday."* *"Waiting on legal to confirm."* Nobody writes these down, and they slip.

Togi read your Gmail and Calendar, found every **promise you made** and every one **you were waiting on**, ranked them by deal value and deadline, and put them in a sidebar right inside Gmail. When it saw the matching reply go out, it closed the card by itself.

## Follow one email

Each picture links to that step of the interactive demo.

<table>
  <tr>
    <td width="50%"><a href="https://nikhilmane.com/mytogi/demo/#step-1"><img src="showcase/media/step-1.png" alt="Step 1: an email from Dana hides two promises"></a></td>
    <td width="50%"><a href="https://nikhilmane.com/mytogi/demo/#step-4"><img src="showcase/media/step-4.png" alt="Step 4: cards appear in the Gmail sidebar"></a></td>
  </tr>
  <tr>
    <td><b>1. An email arrives.</b> Dana asks for a pricing sheet by Friday and promises legal sign-off by Wednesday.</td>
    <td><b>2. Togi finds both promises.</b> Rules drop the noise, Gemini reads the rest, and cards appear next to the thread.</td>
  </tr>
  <tr>
    <td><a href="https://nikhilmane.com/mytogi/demo/#step-6"><img src="showcase/media/step-6.png" alt="Step 6: the same commitment on the dashboard"></a></td>
    <td><a href="https://nikhilmane.com/mytogi/demo/#step-9"><img src="showcase/media/step-9.png" alt="Step 9: both promises closed"></a></td>
  </tr>
  <tr>
    <td><b>3. One click to accept.</b> It lands on the dashboard, ranked against every other open deal, synced live.</td>
    <td><b>4. It closes itself.</b> Togi spots the sent pricing sheet and Dana's reply, and asks only when it isn't sure.</td>
  </tr>
</table>

## By the numbers

Two pilot users, April to November 2026, on their real work inboxes. Aggregates only.

| 3,598 | 8,057 | 1,849 | 57% | 15,360 |
|:---:|:---:|:---:|:---:|:---:|
| commitments detected | emails read | meetings processed | of completions closed with no click | Gemini calls |

| | |
|---|---|
| **LLM pipeline** | 8 call sites, 10 shipped detection-prompt versions, each gated by evals before release |
| **Engineering** | 162 PRs, 1,187 backend tests, 9 planned rollouts, a 50-user load test with 0 failures (p95 about 390 ms over WAN) |
| **Surfaces** | Chrome extension (Manifest V3, Gmail sidebar, Web Store up to v1.8.5), a React dashboard and an AI agent chat |

## How it worked

![System overview](showcase/media/diagrams/01-system-overview.svg)

Everything ran on one DigitalOcean droplet behind nginx: a FastAPI API, Celery workers that scanned inboxes on a schedule, Postgres, Redis and Gemini 2.5 Flash. The [architecture page](https://nikhilmane.com/mytogi/architecture/) walks through the infrastructure, the detection pipeline, the commitment lifecycle and how we shipped prompt changes safely.

`Python 3.11` `FastAPI` `SQLAlchemy 2` `Alembic` `Celery` `PostgreSQL 14` `Redis 7` `Socket.IO` `Gemini 2.5 Flash` `LangGraph` `React 18` `TypeScript` `Vite` `TanStack Query` `Tailwind` `shadcn/ui` `Chrome MV3` `InboxSDK` `Docker Compose` `nginx` `DigitalOcean` `GitHub Actions` `Locust` `pytest`

## Read more

| | |
|---|---|
| [Architecture](showcase/docs/architecture.md) | The detection pipeline, completion detection, the waiting-on-others gates and the data model |
| [Stack and infrastructure](showcase/docs/stack.md) | Hosting, services, CI/CD and why each piece was there |
| [Engineering](showcase/docs/engineering.md) | Prompt versioning and eval gates, test layers, scaling, the load test, the security audit, rollouts |
| [Decisions](showcase/docs/decisions.md) | Why we chose X over Y, with the evidence |
| [Usage](showcase/docs/usage.md) | What real usage taught us, with production aggregates ([raw](showcase/docs/stats.json)) |
| [Code tour](showcase/docs/code-tour.md) | Short excerpts of the code we're proudest of |
| [Retro](showcase/docs/retro.md) | What worked, what didn't, and why we stopped |

## Built by

**Anish Mane** and **Nikhil Mane**, both full-stack engineers. See [who built what](showcase/docs/team.md).

<sub>The case study lives in <code>showcase/</code>. Every name, email and thread shown here is invented, and every production number is an aggregate. To re-record the demo video, run `node showcase/tools/record_demo.cjs` (needs Chrome and ffmpeg). Setup and development notes for the app itself are in [DEVELOPMENT.md](DEVELOPMENT.md).</sub>

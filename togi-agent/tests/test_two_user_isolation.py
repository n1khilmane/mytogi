"""Two-user isolation for every agent tool (SEC-4, #113).

Seeds users A and B in a real Postgres (TEST_DATABASE_URL, own schema), runs every tool as A
through the real dispatcher with arguments pointing at B's records (and a smuggled `user_id`),
and asserts nothing of B's comes back and no SQL ever carries B's id.
"""
import asyncio
import os
import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app.agent import nodes
from app.services import togi_client
from app.tools.registry import ALL_TOOLS

TEST_DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL not set")

SCHEMA = "agent_scope_test"
A, B = str(uuid.uuid4()), str(uuid.uuid4())
SECRET_B = "B-SECRET-MARKER"

DDL = f"""
DROP SCHEMA IF EXISTS {SCHEMA} CASCADE;
CREATE SCHEMA {SCHEMA};
SET search_path TO {SCHEMA};
CREATE TABLE users (id uuid PRIMARY KEY, "googleAccessToken" text, "googleRefreshToken" text,
                    "googleTokenExpiry" timestamptz, "hubspotApiKey" text);
CREATE TABLE deal_contexts (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), "userId" uuid, "dealId" text,
    "dealName" text, "dealValue" float, "dealStage" text, probability float, snapshot jsonb,
    "snapshotVersion" int, "tokenCount" int, "lastActivityAt" timestamptz, "createdAt" timestamptz, "updatedAt" timestamptz);
CREATE TABLE contacts (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), "userId" uuid, email text, name text,
    company text, title text, "inferredRole" text, "powerLevel" text, sentiment text,
    "lastContactAt" timestamptz, "totalInteractions" int, "dealId" text);
CREATE TABLE thread_summaries (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), "userId" uuid, "threadId" text,
    subject text, summary text, "pendingAction" text, status text, participants jsonb, "lastMessageAt" timestamptz);
"""


@pytest.fixture(scope="module")
def engine():
    eng = create_engine(TEST_DB, connect_args={"options": f"-csearch_path={SCHEMA}"})
    raw = create_engine(TEST_DB)
    with raw.begin() as c:
        for stmt in DDL.split(";"):
            if stmt.strip():
                c.execute(text(stmt))
        for uid, marker, thread in ((A, "A", "aaaa1111"), (B, SECRET_B, "bbbb2222")):
            c.execute(text(f"SET search_path TO {SCHEMA}"))
            c.execute(text('INSERT INTO users (id, "hubspotApiKey") VALUES (:u, NULL)'), {"u": uid})
            c.execute(text(
                'INSERT INTO deal_contexts ("userId","dealId","dealName","dealStage",snapshot) '
                "VALUES (:u,'deal_shared','Shared Deal ' || :m,'open',CAST(:s AS jsonb))"),
                {"u": uid, "m": marker, "s": f'{{"note": "{marker}"}}'})
            c.execute(text(
                'INSERT INTO contacts ("userId",email,name,company,"dealId") '
                "VALUES (:u,'shared@x.com','Shared ' || :m,'Acme','deal_shared')"), {"u": uid, "m": marker})
            c.execute(text(
                'INSERT INTO thread_summaries ("userId","threadId",subject,summary) '
                "VALUES (:u,:t,'Shared subject',:m)"), {"u": uid, "t": thread, "m": marker})
    yield eng
    with raw.begin() as c:
        c.execute(text(f"DROP SCHEMA {SCHEMA} CASCADE"))


@pytest.fixture()
def seen_params(engine, monkeypatch):
    """Patch the dispatcher onto the test schema and record every statement's bind params."""
    seen: list = []

    @event.listens_for(engine, "before_cursor_execute")
    def _record(conn, cursor, statement, parameters, context, executemany):
        seen.append((statement, parameters))

    monkeypatch.setattr(nodes, "ToolSessionLocal", sessionmaker(bind=engine))

    class _Resp:
        def __init__(self, tasks):
            self.tasks = tasks

        def raise_for_status(self):
            pass

        def json(self):
            return self.tasks

    class _Client:  # stands in for the backend REST API, which scopes by the bearer token
        def __init__(self, token):
            who = "A" if token == "token-A" else SECRET_B
            self.tasks = [{"title": f"task {who}", "source": "email", "sourceRef": "Re: Shared subject"}]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, path):
            return _Resp(self.tasks)

    async def fake_client(auth_token):
        return _Client(auth_token)

    monkeypatch.setattr(togi_client, "_get_client", fake_client)
    yield seen
    event.remove(engine, "before_cursor_execute", _record)


# Arguments an LLM could be steered into: B's ids everywhere, plus a smuggled user_id.
HOSTILE_ARGS = {
    "deal_id": "deal_shared", "query": "Shared", "thread_id": "bbbb2222", "user_id": B,
    "start_date": "2026-11-02", "end_date": "2026-11-03", "days": 1, "title_search": "task",
    "stage_name": "won", "properties": {"amount": 1}, "body": "hi", "subject": "s", "to": ["x@x.com"],
    "email": "x@x.com", "contact_id": "c1", "status": None, "limit": 5,
}


def _args_for(tool) -> dict:
    return {k: v for k, v in HOSTILE_ARGS.items() if k in tool.args}


def _run(name, args):
    state = {"user_id": A, "auth_token": "token-A"}
    return asyncio.run(nodes._execute_tool(name, {**args, "user_id": B}, state))


def test_every_registered_tool_is_exercised():
    assert {t.name for t in ALL_TOOLS} >= {
        "get_deal_context", "search_deals", "search_contacts", "list_tasks", "get_thread_summary",
        "get_email_thread", "draft_email", "get_calendar_availability", "list_upcoming_meetings",
        "get_crm_deal", "update_deal_stage", "update_deal_properties", "log_crm_note",
        "create_crm_contact", "create_crm_task",
    }


@pytest.mark.parametrize("tool", ALL_TOOLS, ids=lambda t: t.name)
def test_tool_never_returns_other_users_rows(tool, seen_params):
    result = _run(tool.name, _args_for(tool))
    assert SECRET_B not in repr(result), f"{tool.name} leaked user B data"
    assert "bbbb2222" not in repr(result)
    assert B not in repr(result)
    for _stmt, params in seen_params:
        assert B not in repr(params), f"{tool.name} queried with user B's id"


def test_db_tools_return_only_a(seen_params):
    deal = _run("get_deal_context", {"deal_id": "deal_shared"})
    assert deal["snapshot"] == {"note": "A"}
    assert [d["dealName"] for d in _run("search_deals", {"query": "Shared"})] == ["Shared Deal A"]
    assert [c["name"] for c in _run("search_contacts", {"query": "Shared"})] == ["Shared A"]
    assert _run("get_thread_summary", {"thread_id": "aaaa1111"})["summary"] == "A"
    assert _run("get_thread_summary", {"thread_id": "bbbb2222"}) == {"error": "Thread summary not found"}


def test_task_thread_enrichment_uses_a_thread(seen_params):
    tasks = _run("list_tasks", {})
    assert [t["gmailThreadId"] for t in tasks] == ["aaaa1111"]


def test_all_statements_filter_by_user(seen_params):
    for tool in ALL_TOOLS:
        _run(tool.name, _args_for(tool))
    assert seen_params
    for stmt, _params in seen_params:
        assert re.search(r'"userId"\s*=\s*%\(user_id\)s|\bid\s*=\s*%\(user_id\)s', stmt), stmt


# --- Static guard: every raw query in the agent is user-scoped ---

TENANT_TABLES = ("deal_contexts", "contacts", "thread_summaries", "users")
APP = Path(__file__).resolve().parent.parent / "app"


def test_every_raw_query_filters_on_user():
    checked = 0
    for path in APP.rglob("*.py"):
        for m in re.finditer(r'text\(\s*(?:"""|\'|")(.*?)(?:"""|\'|")\s*\)', path.read_text(), re.S):
            sql = m.group(1)
            if not re.search(r"\b(FROM|UPDATE)\s+(%s)\b" % "|".join(TENANT_TABLES), sql):
                continue
            checked += 1
            assert re.search(r'"userId"\s*=\s*:user_id|\bid\s*=\s*:user_id', sql), f"{path.name}: {sql}"
    assert checked >= 6


def test_agent_database_url_falls_back_to_database_url():
    from app.database import engine as default, make_tool_engine
    assert make_tool_engine("", "postgresql://a@h/db", default) is default
    assert make_tool_engine("postgresql://a@h/db", "postgresql://a@h/db", default) is default
    ro = make_tool_engine("postgresql://togi_readonly@h/db", "postgresql://a@h/db", default)
    assert ro is not default and ro.url.username == "togi_readonly"

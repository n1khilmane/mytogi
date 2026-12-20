"""Database configuration (shared PostgreSQL with Togi backend)."""
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
from typing import Generator

from app.config import settings

engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Tool queries (deal/contact/thread reads, token reads) run on the agent DB URL so the agent can
# connect as the SELECT-only `togi_readonly` role (SEC-4/SEC-2). agent_* writes and the session
# check keep using DATABASE_URL. Falls back to DATABASE_URL when AGENT_DATABASE_URL is unset.
def make_tool_engine(agent_url: str, database_url: str, default_engine):
    if not agent_url or agent_url == database_url:
        return default_engine
    return create_engine(agent_url, pool_pre_ping=True, pool_size=5, max_overflow=10, echo=False)


tool_engine = make_tool_engine(settings.AGENT_DATABASE_URL, settings.DATABASE_URL, engine)

ToolSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=tool_engine)

Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

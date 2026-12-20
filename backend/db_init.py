"""Database initialization script."""
import sys

import structlog

from app.database import engine
from app.models import Base

logger = structlog.get_logger()


def init_database():
    """Initialize database tables."""
    try:
        logger.info("Creating database tables...")
        Base.metadata.create_all(bind=engine)
        logger.info("Database tables created successfully!")
        return True
    except Exception as e:
        logger.error("Error creating database tables", error=str(e))
        return False


if __name__ == "__main__":
    success = init_database()
    sys.exit(0 if success else 1)

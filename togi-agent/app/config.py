"""Agent service configuration."""
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Agent settings loaded from environment variables."""

    # Server
    PORT: int = 3002
    ENVIRONMENT: str = "development"

    # Database (shared with Togi backend)
    DATABASE_URL: str
    # Optional read-only URL (role `togi_readonly`) for the agent's tool queries; falls back to DATABASE_URL.
    AGENT_DATABASE_URL: str = ""

    # Togi Backend
    TOGI_BACKEND_URL: str = "http://localhost:3001"

    # JWT (must match backend)
    JWT_SECRET: str
    JWT_ALGORITHM: str = "HS256"

    # Must match the backend: decrypts users.google*/hubspotApiKey (app/crypto.py)
    TOKEN_ENCRYPTION_KEY: str

    @field_validator("TOKEN_ENCRYPTION_KEY")
    @classmethod
    def _valid_fernet_keys(cls, v: str) -> str:
        """Fail at startup, not at the first Google sign-in, on an empty/placeholder/bad key."""
        from cryptography.fernet import Fernet
        keys = [k.strip() for k in v.split(",") if k.strip()]
        if not keys:
            raise ValueError("TOKEN_ENCRYPTION_KEY is empty")
        for k in keys:
            Fernet(k)  # raises on anything that is not a 32-byte url-safe base64 key
        return v

    # Rollout aid, must match the backend: accept old session-less JWTs. Keep False.
    ALLOW_LEGACY_TOKENS: bool = False

    # Google Gemini AI
    GEMINI_API_KEY: str = ""

    # Google OAuth
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""

    # HubSpot
    HUBSPOT_API_URL: str = "https://api.hubapi.com"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


settings = Settings()

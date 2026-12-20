import os

# Dummy Fernet key for app.crypto (same test key as backend/tests/conftest.py).
os.environ.setdefault("TOKEN_ENCRYPTION_KEY", "dGVzdC1rZXktZm9yLXB5dGVzdC1vbmx5LTMyYnl0ZXM=")

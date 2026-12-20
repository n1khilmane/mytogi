"""Minimal fake of the Gmail API client surface scan_emails_for_user touches.

Serves list()/get() from fixture messages; routes 'in:sent' queries to the
sent bucket so the post-loop Channel-2 scan sees only sent mail.
"""
import base64


def build_gmail_resource(msg: dict) -> dict:
    """Fixture message → Gmail API message-resource shape (single text/plain part)."""
    headers = [
        {"name": "Subject", "value": msg.get("subject", "")},
        {"name": "From", "value": msg.get("from", "")},
        {"name": "To", "value": msg.get("to", "")},
    ]
    if msg.get("cc"):
        headers.append({"name": "Cc", "value": msg["cc"]})
    for name, value in (msg.get("headers") or {}).items():
        if value is not None:
            headers.append({"name": name, "value": value})
    body_data = base64.urlsafe_b64encode(
        (msg.get("body") or "").encode("utf-8")
    ).decode("ascii")
    return {
        "id": msg["id"],
        "threadId": msg.get("threadId") or msg["id"],
        "internalDate": msg.get("internalDate", "1754600000000"),
        "snippet": (msg.get("body") or "")[:100],
        "payload": {
            "mimeType": "text/plain",
            "headers": headers,
            "body": {"data": body_data},
        },
    }


class _Exec:
    def __init__(self, payload):
        self._payload = payload

    def execute(self):
        return self._payload


class FakeGmailService:
    def __init__(self, inbox=None, sent=None):
        self._inbox = [build_gmail_resource(m) for m in (inbox or [])]
        self._sent = [build_gmail_resource(m) for m in (sent or [])]
        self._by_id = {m["id"]: m for m in self._inbox + self._sent}

    # gmail.users().messages().list(...) / .get(...) / .threads().get(...)
    def users(self):
        return self

    def messages(self):
        return self

    def threads(self):
        return self

    def list(self, userId="me", q="", maxResults=50, **kwargs):
        bucket = self._sent if "in:sent" in (q or "") else self._inbox
        return _Exec({"messages": [{"id": m["id"]} for m in bucket]})

    def get(self, userId="me", id=None, format=None, **kwargs):
        if id in self._by_id:
            payload = self._by_id[id]
        else:
            # thread get — return all messages sharing the thread id
            payload = {
                "id": id,
                "messages": [m for m in self._by_id.values() if m["threadId"] == id],
            }
        return _Exec(payload)

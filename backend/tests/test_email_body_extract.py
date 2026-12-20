"""_extract_email_body must find text at any multipart depth."""
import base64

from app.services.gmail.gmail import _extract_email_body


def _b(s):
    return base64.urlsafe_b64encode(s.encode()).decode()


def _part(mime, text=None, parts=None):
    p = {"mimeType": mime, "body": {"data": _b(text)} if text else {}}
    if parts:
        p["parts"] = parts
    return p


def test_flat_plain():
    assert _extract_email_body({"payload": {"body": {"data": _b("hi")}}}) == "hi"


def test_depth_two_alternative():
    msg = {"payload": _part("multipart/mixed", parts=[
        _part("multipart/alternative", parts=[_part("text/plain", "done, attached")])])}
    assert _extract_email_body(msg) == "done, attached"


def test_depth_three_related_alternative():
    msg = {"payload": _part("multipart/mixed", parts=[
        _part("multipart/related", parts=[
            _part("multipart/alternative", parts=[
                _part("text/plain", "sent it"), _part("text/html", "<p>sent it</p>")]),
            _part("image/png")])])}
    assert _extract_email_body(msg) == "sent it"


def test_html_fallback_deep():
    msg = {"payload": _part("multipart/mixed", parts=[
        _part("multipart/related", parts=[_part("multipart/alternative", parts=[
            _part("text/html", "<p>all done</p>")])])])}
    assert "all done" in _extract_email_body(msg)


def test_attached_message_and_text_attachment_skipped():
    attached = _part("message/rfc822", parts=[_part("text/plain", "forwarded old text")])
    txt = {**_part("text/plain", "attachment contents"), "filename": "notes.txt"}
    msg = {"payload": _part("multipart/mixed", parts=[_part("text/plain", "my reply"), attached, txt])}
    assert _extract_email_body(msg) == "my reply"

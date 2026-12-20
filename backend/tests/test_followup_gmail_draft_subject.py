"""Follow-up Gmail draft subject: "Re:" only inside an existing thread (pure)."""
from app.services.followup.gmail_draft import reply_subject


def test_reply_subject_prefixes_only_in_thread():
    assert reply_subject("Order form", in_thread=True) == "Re: Order form"
    assert reply_subject("RE: Order form", in_thread=True) == "RE: Order form"
    assert reply_subject("Order form", in_thread=False) == "Order form"

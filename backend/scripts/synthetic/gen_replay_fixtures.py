"""Generate the synthetic L1 replay scenarios in tests/fixtures/replay/.

Every person, company, domain, thread and LLM response here is invented. The
scenarios mirror the *shapes* the pipeline saw in production (internal asks,
vendor threads, recruiter relays, calendar invites, meeting stubs, empty
detections) so the replay suite still pins kill-filter, routing,
post-processing and persistence behaviour, without carrying any real mail.

    python -m scripts.synthetic.gen_replay_fixtures      # from backend/

Re-running is deterministic: ids are derived from the scenario name.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
OUT_DIR = BACKEND_DIR / "tests" / "fixtures" / "replay"

ORG = "lumen-instruments.example"
ALEX = f"alex.rivera@{ORG}"   # account 1 (sales lead)
SAM = f"sam.okafor@{ORG}"     # account 2 (sales ops)
PROMPT_VERSION = "detect_v2_4_orgchart"
DEFAULT_FLAGS = {"ENABLE_COMPOSITION_V22": True, "ENABLE_COUNTERPARTY_EMAIL_DEDUP": True}


def _hid(name: str, n: int = 8) -> str:
    return hashlib.sha256(name.encode()).hexdigest()[:n]


def _commitment(title, description, source_text, cp_name, cp_email, *, ctx="__internal__",
                ctype="response", deadline=None, minutes=15, flags=None, conf="medium"):
    level = {"high": "high", "medium": "medium"}[conf]
    return {
        "type": ctype,
        "output_class": "user_commitment",
        "direction": "made",
        "explicit_or_implicit": "explicit",
        "title": title,
        "description": description,
        "estimated_minutes": minutes,
        "source_text": source_text,
        "counterparty_name": cp_name,
        "counterparty_email_or_domain": cp_email,
        "context_label": ctx,
        "relates_to_atomic_index": None,
        "action_deadline_iso": deadline,
        "is_vague": False,
        "flags": flags or [],
        "confidence": {"action": "high", "actor": "high" if conf == "high" else "medium",
                       "temporal": "high" if deadline else "medium", "composite": level},
    }


def _response(commitments: list[dict]) -> str:
    return "```json\n" + json.dumps({"commitments": commitments}, indent=2, ensure_ascii=False) + "\n```"


def _expected(n_atomic: int, n_user: int | None = None, *, killed=False, count=None):
    exp = {"email_processed": {"killFilterPassed": not killed}}
    if killed or n_atomic == 0 or count == 0:
        exp.update({"min_commitments_by_class": {}, "atomic_count_detected": 0 if killed else n_atomic,
                    "commitment_count": 0})
    else:
        exp.update({"min_commitments_by_class": {"user_commitment": 1},
                    "atomic_count_detected": n_atomic})
    return exp


def scenario(name, *, account, subject, sender, body, commitments=(), seed_domains=(ORG,),
             killed=False, count=None, flags=None, description=None, meeting_stub=False, folder="commitment_detection"):
    sid = f"{folder}_{_hid(name)}" if folder == "commitment_detection" else name
    msg_id = f"replay{_hid(name)}-{_hid(name + 'm', 1)}" if meeting_stub else _hid(name + "msg", 16)
    data = {
        "scenario_id": sid,
        "provenance": {
            "source": "synthetic",
            "generator": "scripts/synthetic/gen_replay_fixtures.py",
            "account": account,
            "prompt_version": PROMPT_VERSION,
        },
        "user": {"email": account, "org_domains": [ORG]},
        "gmail_message": {"id": msg_id, "threadId": msg_id, "subject": subject, "from": sender,
                          "to": account, "body": body},
        "seed": {"sender_reply_history": list(seed_domains)},
        "llm_calls": [{"call_site": "detect_commitments", "mode": "normal", "prompt_version": PROMPT_VERSION,
                       "response_text": _response(list(commitments))}],
        "flags": {**DEFAULT_FLAGS, **(flags or {})},
        "expected": _expected(len(commitments), len(commitments), killed=killed, count=count),
    }
    if description:
        data["description"] = description
    return folder, sid, data


INVITE_BODY = (
    "{title}\r\n{day} ⋅ {time}\r\nEastern Time - New York\r\n\r\n"
    "Join with Google Meet\r\nhttps://meet.example/abc-defg-hij\r\n\r\n"
    "Organizer\r\n{org_name}\r\n{org_email}\r\n\r\nGuests\r\n{org_name} - organizer\r\n{guest}\r\n\r\n"
    "View all guest info\r\n\r\nReply for {guest_email}\r\n\r\nInvitation from Google Calendar\r\n"
    "You are receiving this email because you are an attendee on the event."
)


def build() -> list[tuple[str, str, dict]]:
    p = lambda local: f"{local}@{ORG}"  # noqa: E731
    out = []

    # ---- internal asks that produce one commitment -------------------------
    out.append(scenario(
        "internal_feedback_by_month_end", account=ALEX,
        subject="pricing one-pager v2 ready for review",
        sender=f"Priya Nair <{p('priya.nair')}>",
        body="can I get your feedback on v2 by Friday?\r\nwe agreed to have it final by the end of the month, "
             "wanted to give you more time but I've been underwater\r\nhttps://docs.example/one-pager-v2",
        commitments=[_commitment(
            "Review pricing one-pager v2", "Give Priya Nair feedback on the pricing one-pager v2 by end of month",
            "can I get your feedback on v2 by Friday?", "Priya Nair", p("priya.nair"),
            deadline="2026-07-31", conf="high")],
    ))
    out.append(scenario(
        "office_desk_request", account=ALEX,
        subject="your desk at the Denver office :)",
        sender=f"Hana Sato <{p('hana.sato')}>",
        body="Hi Alex,\r\n\r\nwe're finalising the seating plan for the Denver office. Could you tell me by "
             "next week whether you want a fixed desk or a hot desk?\r\n\r\nThanks!\r\nHana",
        commitments=[_commitment(
            "Tell Hana desk preference for Denver office", "Reply to Hana Sato with fixed vs hot desk preference",
            "Could you tell me by next week whether you want a fixed desk or a hot desk?", "Hana Sato", p("hana.sato"))],
    ))
    out.append(scenario(
        "coaching_form_followup", account=ALEX,
        subject="Re: Invitation to respond to the form \"Sales Coaching Session Feedback\"",
        sender=f"Sam Okafor <{SAM}>",
        body="Alex - reminder to fill in the coaching feedback form when you get a chance, I need everyone's "
             "answers before I compile the summary.\r\n\r\n> On Mon, Sam Okafor wrote:\r\n> Please fill in the form "
             "after your session.\r\n" + ("> previous thread line\r\n" * 60),
        commitments=[_commitment(
            "Fill in sales coaching feedback form", "Complete the coaching session feedback form for Sam Okafor",
            "reminder to fill in the coaching feedback form", "Sam Okafor", SAM, ctype="standard")],
    ))
    out.append(scenario(
        "training_day_completion", account=ALEX,
        subject="Demo Day completion",
        sender=f"Leo Fischer <{p('leo.fischer')}>",
        body="Hi Alex,\r\n\r\nplease confirm you completed the product demo day modules by June 12 so I can close "
             "out the onboarding checklist.\r\n\r\nBest,\r\nLeo",
        commitments=[_commitment(
            "Confirm demo day modules completed", "Confirm to Leo Fischer that demo day modules are done by June 12",
            "please confirm you completed the product demo day modules by June 12", "Leo Fischer", p("leo.fischer"),
            ctype="standard", deadline="2026-06-12", conf="high")],
    ))
    out.append(scenario(
        "offboarding_reply_from_self", account=SAM,
        subject="Re: CRM seat offboarding process",
        sender=f"Alex Rivera <{ALEX}>",
        body="Sam, I'll send Marco the list of seats to deactivate today.\r\n\r\n> On Tue, Marco Bianchi wrote:\r\n"
             "> Can someone send me the seat list?\r\n",
        commitments=[_commitment(
            "Send Marco the CRM seat list", "Send Marco Bianchi the list of CRM seats to deactivate",
            "I'll send Marco the list of seats to deactivate today", "Marco Bianchi", p("marco.bianchi"))],
    ))

    # ---- multi-atomic ------------------------------------------------------
    out.append(scenario(
        "crm_offboarding_two_asks", account=SAM,
        subject="Re: CRM seat offboarding process",
        sender=f"Marco Bianchi <{p('marco.bianchi')}>",
        body="Hi Sam,\r\n\r\ntwo things before we cancel the CRM contract:\r\n1. export the open-opportunity report "
             "for your team\r\n2. send me the list of seats that can be deactivated\r\n\r\nThanks,\r\nMarco\r\n"
             + ("\r\n> quoted policy text line" * 80),
        commitments=[
            _commitment("Export open-opportunity report", "Export the team's open-opportunity report for Marco Bianchi",
                        "export the open-opportunity report for your team", "Marco Bianchi", p("marco.bianchi"),
                        ctx="CRM offboarding"),
            _commitment("Send seat deactivation list", "Send Marco Bianchi the list of CRM seats to deactivate",
                        "send me the list of seats that can be deactivated", "Marco Bianchi", p("marco.bianchi"),
                        ctx="CRM offboarding"),
        ],
    ))
    relay = "e+q8xk2m.lumen@hiring-relay.example"
    out.append(scenario(
        "recruiter_relay_candidate", account=SAM,
        subject="Re: Your Lumen Instruments case challenge",
        sender=f"Jamie Cole <{relay}>",
        body="Hi Sam,\r\n\r\nthanks for the case study. Could you share the evaluation rubric and confirm the "
             "interview slot for Thursday?\r\n\r\nBest,\r\nJamie\r\n" + ("\r\n> earlier message" * 120),
        seed_domains=("hiring-relay.example",),
        commitments=[
            _commitment("Share evaluation rubric with Jamie", "Send Jamie Cole the case-study evaluation rubric",
                        "Could you share the evaluation rubric", "Jamie Cole", "hiring-relay.example", ctx="Jamie Cole"),
            _commitment("Confirm Thursday interview slot", "Confirm Jamie Cole's Thursday interview slot",
                        "confirm the interview slot for Thursday", "Jamie Cole", "hiring-relay.example", ctx="Jamie Cole"),
        ],
    ))
    out.append(scenario(
        "finance_bank_account", account=ALEX,
        subject="Bank account for the EU entity",
        sender=f"Ivan Petrov <{p('ivan.petrov')}>",
        body="Hi all,\r\n\r\nfor the new EU entity bank account we need each director to (a) not sign anything "
             "before legal approves and (b) send me a scanned ID by Wednesday.\r\n\r\nIvan",
        commitments=[
            _commitment("Hold signatures until legal approves", "Do not sign bank documents before legal approval",
                        "not sign anything before legal approves", "Ivan Petrov", p("ivan.petrov"),
                        ctype="constraint", ctx="EU entity bank account", flags=["group_context"]),
            _commitment("Send Ivan a scanned ID", "Send Ivan Petrov a scanned ID for the bank account",
                        "send me a scanned ID by Wednesday", "Ivan Petrov", p("ivan.petrov"),
                        ctx="EU entity bank account", flags=["group_context"]),
        ],
    ))
    out.append(scenario(
        "tool_setup_three_tasks", account=ALEX,
        subject="Note-taker business setup",
        sender=f"\"Sofia Costa\" <{p('sofia.costa')}>",
        body="Hi Alex,\r\n\r\nfor the note-taker business plan could you: create the workspace, invite the sales "
             "team, and reply with the admin email you want on the invoice?\r\n\r\nThanks, Sofia",
        commitments=[
            _commitment("Create note-taker workspace", "Create the business workspace for the note-taker tool",
                        "create the workspace", "Sofia Costa", p("sofia.costa"), ctype="standard",
                        ctx="Note-taker setup"),
            _commitment("Invite sales team to note-taker", "Invite the sales team to the note-taker workspace",
                        "invite the sales team", "Sofia Costa", p("sofia.costa"), ctype="standard",
                        ctx="Note-taker setup"),
            _commitment("Reply with invoice admin email", "Tell Sofia Costa which admin email goes on the invoice",
                        "reply with the admin email you want on the invoice", "Sofia Costa", p("sofia.costa"),
                        ctx="Note-taker setup"),
        ],
    ))

    # ---- external vendor ---------------------------------------------------
    out.append(scenario(
        "external_abstract_review", account=SAM,
        subject="Conference abstract",
        sender="Tom Becker <tom@corvid-optics.example>",
        body="Hi Sam,\r\n\r\nattached is the draft abstract for the photonics conference. Can your team review the "
             "application section and send comments back?\r\n\r\nCheers,\r\nTom\r\n" + ("\r\nabstract text" * 90),
        seed_domains=("corvid-optics.example",),
        commitments=[_commitment(
            "Review conference abstract application section",
            "Send Tom Becker comments on the abstract's application section",
            "Can your team review the application section and send comments back?", "Tom Becker",
            "tom@corvid-optics.example", ctx="Conference abstract", flags=["group_context"])],
    ))

    # ---- long threads where the model found nothing ------------------------
    for name, subj, sender, body in [
        ("vendor_thread_fyi", "Re: University lab - timing module quote", f"Grace Kim <{p('grace.kim')}>",
         "FYI the university lab placed the PO, nothing needed from you.\r\n" + ("> quoted quote line\r\n" * 150)),
        ("recruiting_workflow_update", "Re: Recruiting workflow update", f"Sam Okafor <{SAM}>",
         "Thanks all, the new workflow is live from Monday. No action needed.\r\n" + ("> older reply\r\n" * 60)),
        ("release_planning_thanks", "Release planning v2.23.0 - thank you & process improvements",
         f"Omar Haddad <{p('omar.haddad')}>",
         "Team, thanks for the smooth release. Notes on process improvements below for reference.\r\n"
         + ("- improvement note\r\n" * 100)),
        ("roadmap_reply_fyi", "Re: North America market release roadmap", f"Sam Okafor <{SAM}>",
         "Sharing the updated roadmap deck for visibility.\r\n" + ("> roadmap detail\r\n" * 150)),
        ("coaching_form_thread_noop", "Re: Invitation to respond to the form \"Sales Coaching Session Feedback\"",
         f"Sam Okafor <{SAM}>", "Form closed, thanks everyone.\r\n" + ("> earlier\r\n" * 150)),
        ("empty_subject_note", "", f"Hana Sato <{p('hana.sato')}>",
         "Hi Alex, just a heads-up that the office is closed on Friday for maintenance. Enjoy the long weekend!\r\n"
         + ("\r\n" * 10) + "Hana"),
    ]:
        out.append(scenario(name, account=SAM if sender.startswith(("Grace", "Omar")) else ALEX,
                            subject=subj, sender=sender, body=body))

    # ---- calendar machine mail: killed by rule 1m --------------------------
    invite = INVITE_BODY.format(title="Alex <> Sam", day="Monday Jul 20, 2026", time="1:30pm – 2pm",
                                org_name="Sam Okafor", org_email=SAM, guest="Alex Rivera", guest_email=ALEX)
    attend = [_commitment("Attend meeting with Sam Okafor", "Attend meeting with Sam Okafor on Monday, July 20",
                          "Invitation: Alex <> Sam @ Mon Jul 20, 2026 1:30pm - 2pm (EDT) (Alex Rivera)",
                          "Sam Okafor", SAM, ctype="meeting_prep", deadline="2026-07-20T13:30:00-04:00",
                          minutes=30, conf="high")]
    kill_desc = ("Kill rule 1m (Sep 2026): Google-Calendar machine mail ('Invitation:' / RSVP / update) is killed "
                 "before detection; the meetings pipeline covers the event.")
    for name in ("calendar_invite_1on1", "calendar_invite_1on1_resend"):
        out.append(scenario(name, account=ALEX, subject="Invitation: Alex <> Sam @ Mon Jul 20, 2026 1:30pm - 2pm (EDT) (Alex Rivera)",
                            sender=f"Sam Okafor <{SAM}>", body=invite, commitments=attend, killed=True,
                            description=kill_desc))
    invite2 = INVITE_BODY.format(title="Alex / Grace", day="Wednesday Jul 15, 2026", time="2:30pm – 3:15pm",
                                 org_name="Grace Kim", org_email=p("grace.kim"), guest="Alex Rivera", guest_email=ALEX)
    out.append(scenario(
        "calendar_invite_weekly", account=ALEX,
        subject="Invitation: Alex / Grace @ Wed Jul 15, 2026 2:30pm - 3:15pm (EDT) (Alex Rivera)",
        sender=f"Grace Kim <{p('grace.kim')}>", body=invite2, killed=True, description=kill_desc,
        commitments=[_commitment("Attend meeting with Grace Kim", "Attend weekly with Grace Kim on July 15",
                                 "Alex / Grace\nWednesday Jul 15, 2026", "Grace Kim", p("grace.kim"),
                                 ctype="meeting_prep", deadline="2026-07-15T14:30:00", minutes=45, conf="high")],
    ))
    out.append(scenario(
        "meeting_attendance_off", account=ALEX, folder="flag_matrix",
        subject="Invitation: Alex <> Sam @ Mon Jul 20, 2026 1:30pm - 2pm (EDT) (Alex Rivera)",
        sender=f"Sam Okafor <{SAM}>", body=invite, commitments=attend, killed=True,
        flags={"ENABLE_MEETING_ATTENDANCE_SUPPRESSION": False},
        description=("Flag-matrix variant kept as a regression guard: with ENABLE_MEETING_ATTENDANCE_SUPPRESSION off, "
                     "a calendar invite must STILL produce nothing - kill rule 1m drops Google-Calendar machine mail "
                     "before detection regardless of the attendance flag."),
    ))

    # ---- meeting stubs ("Attendees:" pseudo-mail from the meetings feed) ----
    for name, subj, attendees, body, acct in [
        ("meeting_watch_party", "final watch party", "", "watch party in the lounge", SAM),
        ("meeting_1on1_self_only", "Alex <> Sam", ALEX, "agenda tbd", ALEX),
        ("meeting_weekly_grace", "Weekly Grace <> Sam", p("grace.kim"), "weekly sync notes", SAM),
        ("meeting_office_day", "Office", "", "office", ALEX),
        ("meeting_office_block", "Office (Denver)", "", "in office day", ALEX),
        ("meeting_team_dinner", "dinner downtown", "", "team dinner", ALEX),
        ("meeting_flight", "Flight to Denver (XA 2531)", "",
         "Flight XA 2531 Boston -> Denver, departs 08:15, arrives 10:55. Booking ref ABC123. Seat 14C. "
         "Check-in opens 24h before departure. Baggage: 1 x 23kg. Operated by Example Air." + " " * 60, ALEX),
        ("meeting_sync_notes_link", "Product sync-up", "",
         "<a href=\"https://docs.example/meeting-notes\" class=\"pastedDriveLink-0\">Meeting notes</a>", ALEX),
        ("meeting_weekly_leo", "Weekly - Alex / Leo", p("leo.fischer"), "weekly 1:1", ALEX),
        ("meeting_weekly_omar", "Weekly Omar <> Sam", p("omar.haddad"), "weekly 1:1", SAM),
        ("meeting_vendor_review", "Lumen / CRM vendor review",
         ", ".join(p(x) for x in ("grace.kim", "hana.sato", "leo.fischer", "omar.haddad", "sofia.costa")),
         "quarterly vendor review agenda", SAM),
        ("meeting_hotel_stay", "Stay at Example Hotel Denver",
         "", "Hotel booking: Example Hotel Denver, 2 nights, check-in 15:00, check-out 11:00. Confirmation 99887766. "
         "Breakfast included. Free cancellation until 48h before arrival. Address: 1 Example St, Denver." + " " * 60, ALEX),
        ("meeting_hotel_stay_dup", "Stay at Example Hotel Denver (copy)",
         "", "Hotel booking: Example Hotel Denver, 2 nights, check-in 15:00, check-out 11:00. Confirmation 99887766. "
         "Breakfast included. Free cancellation until 48h before arrival. Address: 1 Example St, Denver." + " " * 60, ALEX),
        ("meeting_team_review", "Team pipeline review",
         ", ".join(p(x) for x in ("grace.kim", "omar.haddad", "sofia.costa")), "pipeline", SAM),
        ("meeting_weekly_resource_room", "weekly meeting Alex / Ivan",
         f"{p('ivan.petrov')}, room-4b@resource.calendar.example",
         "Weekly 1:1. Room 4B booked. Dial-in details in the calendar event. Bring Q3 pipeline numbers and the "
         "renewal list. Notes doc linked in the event description." + " " * 80, ALEX),
        ("meeting_weekly_hana", "Weekly Hana <> Sam", p("hana.sato"), "weekly 1:1", SAM),
        ("meeting_standup_resource", "Weekly Grace <> Sam", f"{p('grace.kim')}, room-2a@resource.calendar.example",
         "weekly 1:1", SAM),
        ("meeting_office_short", "Office (HQ)", "", "office", ALEX),
    ]:
        out.append(scenario(name, account=acct, subject=subj, sender=f"Attendees: {attendees}".rstrip(),
                            body=body, meeting_stub=True))

    out.append(scenario(
        "meeting_lunch_suppressed", account=SAM, subject="lunch", sender="Attendees:", body="lunch",
        meeting_stub=True, count=0,
        commitments=[_commitment("Attend lunch", "Attend lunch", "lunch", "__internal__", "__internal__",
                                 ctype="meeting_prep", ctx="lunch", deadline="2026-07-20", minutes=60, conf="high")],
        description=("Meeting-attendance suppression (Aug 2026): the recorded atomic is 'Attend lunch' - a bare "
                     "attendance, dropped before the Composition Layer, so the email yields no commitment."),
    ))
    # count=0 with one atomic: keep atomic_count_detected at 1
    out[-1][2]["expected"] = {"email_processed": {"killFilterPassed": True}, "min_commitments_by_class": {},
                              "atomic_count_detected": 1, "commitment_count": 0}
    return out


def main() -> None:
    for folder, sid, data in build():
        target = OUT_DIR / folder / f"{sid}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(build())} scenarios to {OUT_DIR}")


if __name__ == "__main__":
    main()

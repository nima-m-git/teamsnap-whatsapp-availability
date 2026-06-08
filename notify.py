"""
Main notification script.

Finds players who haven't responded to upcoming games and sends them a
WhatsApp reminder via Twilio. Players can reply YES/NO/MAYBE and webhook.py
will update TeamSnap automatically.

Usage:
  DRY_RUN=true python notify.py        # prints messages, no sends (default)
  DRY_RUN=false python notify.py       # live send
"""

import json
import os
import requests as http_requests
from datetime import datetime, timezone
from dotenv import load_dotenv
from twilio.rest import Client as TwilioClient
from teamsnap_client import TeamSnapClient

load_dotenv(override=True)

DRY_RUN = os.getenv("DRY_RUN", "true").lower() != "false"
DAYS_AHEAD = int(os.getenv("DAYS_AHEAD", "7"))
GAMES_ONLY = os.getenv("GAMES_ONLY", "true").lower() != "false"
TWILIO_FROM = os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
TWILIO_CONTENT_SID = os.getenv("TWILIO_CONTENT_SID")  # optional: quick-reply buttons template SID
TEAM_NAME = os.getenv("TEAM_NAME", "")
TEST_PHONE = os.getenv("TEST_PHONE")  # if set, redirect one message here for testing
PENDING_FILE = os.path.join(os.path.dirname(__file__), "pending_responses.json")
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "")        # e.g. https://your-app.onrender.com
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")


def build_event_label(event: dict) -> str:
    opponent = (event.get("opponent_name") or "").strip()
    if opponent and TEAM_NAME:
        return f"Game {TEAM_NAME} vs. {opponent}"
    if opponent:
        return f"Game vs. {opponent}"
    return event.get("name") or "the next game"


def format_date(start_raw: str) -> str:
    try:
        dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
        return dt.strftime("%A %-d %B at %-I:%M %p")
    except (ValueError, AttributeError):
        return start_raw or "TBD"


def build_location(event: dict, ts: TeamSnapClient) -> str:
    loc_id = event.get("location_id")
    if loc_id:
        loc = ts.get_location(loc_id)
        parts = [
            loc.get("name") or event.get("location_name"),
            loc.get("address"),
            loc.get("city"),
        ]
        result = ", ".join(p for p in parts if p)
        if result:
            return result
    return event.get("location_name") or ""


def format_message(member: dict, event: dict, location: str) -> str:
    first = member.get("first_name", "")
    lines = [
        f"Hi {first}.",
        f"Reminder: you haven't marked your availability for {build_event_label(event)} on {format_date(event.get('start_date', ''))}.",
    ]
    if location:
        lines.append(f"Location: {location}.")
    lines.append("Reply YES, NO, or MAYBE to update your availability.")
    return "\n\n".join(lines)


def send_whatsapp(twilio: TwilioClient, to_number: str, member: dict, event: dict, body: str, location: str) -> str:
    kwargs = dict(from_=TWILIO_FROM, to=f"whatsapp:{to_number}")
    if TWILIO_CONTENT_SID:
        kwargs["content_sid"] = TWILIO_CONTENT_SID
        kwargs["content_variables"] = json.dumps({
            "1": member.get("first_name", ""),
            "2": build_event_label(event),
            "3": format_date(event.get("start_date", "")),
            "4": location or "TBD",
        })
    else:
        kwargs["body"] = body
    msg = twilio.messages.create(**kwargs)
    return msg.sid


def main():
    mode = "DRY RUN" if DRY_RUN else "LIVE"
    if TEST_PHONE:
        mode += f" · TEST→{TEST_PHONE}"
    print(f"\n=== notify.py [{mode}] — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} ===\n")

    ts = TeamSnapClient()
    twilio = None if DRY_RUN else TwilioClient(
        os.environ["TWILIO_ACCOUNT_SID"],
        os.environ["TWILIO_AUTH_TOKEN"],
    )

    # In test mode, find the member whose phone matches TEST_PHONE so replies
    # update their own availability rather than the displayed player's.
    test_member = None
    if TEST_PHONE:
        all_members = ts.get_members()
        for m in all_members:
            if ts.get_e164_phone(m["id"]) == TEST_PHONE:
                test_member = m
                print(f"[TEST] Replies will update availability for: "
                      f"{m.get('first_name')} {m.get('last_name')}\n")
                break
        if not test_member:
            print(f"[TEST] Warning: no member found with phone {TEST_PHONE} — "
                  f"replies will update the displayed player's availability\n")

    events = ts.get_upcoming_events(days_ahead=DAYS_AHEAD, games_only=GAMES_ONLY)
    print(f"Upcoming {'games' if GAMES_ONLY else 'events'} in next {DAYS_AHEAD} days: {len(events)}\n")

    total_sent = 0
    total_skipped = 0
    pending = {}

    for event in events:
        eid = event.get("id")
        ename = build_event_label(event)

        availabilities = ts.get_availabilities(eid)
        avail_by_member = {a["member_id"]: a for a in availabilities}
        location = build_location(event, ts)

        non_responders = ts.get_non_responders(eid)
        print(f"[{ename}] {len(non_responders)} non-responders — {format_date(event.get('start_date',''))} — {location or 'no location'}")

        for member in non_responders:
            mid = member.get("id")
            name = f"{member.get('first_name')} {member.get('last_name')}"
            phone = ts.get_e164_phone(mid)

            if not phone:
                print(f"  SKIP {name} — no phone number")
                total_skipped += 1
                continue

            avail_id = avail_by_member.get(mid, {}).get("id")
            display_member = test_member if (TEST_PHONE and test_member) else member
            message = format_message(display_member, event, location)

            # In test mode, point the pending entry at the tester's own record
            if TEST_PHONE and test_member:
                tmid = test_member.get("id")
                entry = {
                    "member_id": tmid,
                    "event_id": eid,
                    "availability_id": avail_by_member.get(tmid, {}).get("id"),
                    "member_name": f"{test_member.get('first_name')} {test_member.get('last_name')}",
                    "event_name": ename,
                    "event_date": event.get("start_date", ""),
                }
            else:
                entry = {
                    "member_id": mid,
                    "event_id": eid,
                    "availability_id": avail_id,
                    "member_name": name,
                    "event_name": ename,
                    "event_date": event.get("start_date", ""),
                }

            if TEST_PHONE:
                if TEST_PHONE not in pending:
                    print(f"  [TEST] → {name} redirected to {TEST_PHONE}:\n    {message}")
                    pending.setdefault(TEST_PHONE, []).append(entry)
                    if not DRY_RUN:
                        try:
                            sid = send_whatsapp(twilio, TEST_PHONE, display_member, event, message, location)
                            print(f"  SENT sid={sid}")
                            total_sent += 1
                        except Exception as e:
                            print(f"  ERROR: {e}")
                            total_skipped += 1
                else:
                    print(f"  [TEST] SKIP {name} — test mode, one message only")
                continue

            if DRY_RUN:
                print(f"  [DRY] → {name} ({phone}):\n    {message}")
            else:
                try:
                    sid = send_whatsapp(twilio, phone, member, event, message, location)
                    print(f"  SENT → {name} ({phone}) sid={sid}")
                    total_sent += 1
                except Exception as e:
                    print(f"  ERROR → {name} ({phone}): {e}")
                    total_skipped += 1
                    continue

            pending.setdefault(phone, []).append(entry)

    existing = {}
    if os.path.exists(PENDING_FILE):
        with open(PENDING_FILE) as f:
            existing = json.load(f)
    existing.update(pending)
    with open(PENDING_FILE, "w") as f:
        json.dump(existing, f, indent=2)
    print(f"\nPending responses written to pending_responses.json")

    if WEBHOOK_URL and pending:
        try:
            headers = {"Content-Type": "application/json"}
            if WEBHOOK_SECRET:
                headers["X-Secret"] = WEBHOOK_SECRET
            r = http_requests.post(
                f"{WEBHOOK_URL.rstrip('/')}/pending",
                json=pending,
                headers=headers,
                timeout=10,
            )
            if r.ok:
                print(f"Pending data pushed to webhook server ({r.json().get('total')} total entries)")
            else:
                print(f"Warning: failed to push pending data to webhook: {r.status_code} {r.text}")
        except Exception as e:
            print(f"Warning: could not reach webhook server: {e}")

    print(f"=== Done. Sent: {total_sent}, Skipped/no-phone: {total_skipped} ===\n")


if __name__ == "__main__":
    main()

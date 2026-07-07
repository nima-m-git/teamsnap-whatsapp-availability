"""
Flask webhook to receive WhatsApp replies and update TeamSnap availability.

Stateless — no local file storage. When a player replies, their phone number
is looked up directly in TeamSnap and any pending availabilities are updated.

Setup:
  Render: set TEAMSNAP_ACCESS_TOKEN, TEAMSNAP_TEAM_ID, TWILIO_* env vars
  Twilio: set webhook URL to https://<your-app>.onrender.com/webhook

Handles:
  "yes" / "y"    → status_code 1 (going)
  "no"  / "n"    → status_code 0 (not going)
  "maybe"        → status_code 2 (maybe)
"""

import os
import re
from datetime import datetime
from flask import Flask, request, Response
from dotenv import load_dotenv
from twilio.twiml.messaging_response import MessagingResponse
from teamsnap_client import TeamSnapClient

load_dotenv(override=True)

app = Flask(__name__)

KEYWORD_MAP = {
    "yes": 1, "y": 1,
    "no": 0,  "n": 0,
    "maybe": 2,
}
HELP_TEXT = "Reply *YES*, *NO*, or *MAYBE* to update your availability."
DAYS_AHEAD = int(os.getenv("DAYS_AHEAD", "14"))
GAMES_ONLY = os.getenv("GAMES_ONLY", "true").lower() != "false"
COUNTRY_CODE = os.getenv("COUNTRY_CODE", "1")


def _normalize_phone(raw: str) -> str | None:
    raw = str(raw).strip()
    if raw.startswith("+"):
        digits = re.sub(r"\D", "", raw)
        return f"+{digits}" if len(digits) >= 7 else None
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return None
    if digits.startswith(COUNTRY_CODE) and len(digits) > len(COUNTRY_CODE) + 6:
        return f"+{digits}"
    if digits.startswith("0"):
        digits = digits[1:]
    return f"+{COUNTRY_CODE}{digits}"


def _format_date(iso_str: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%A %-d %B")
    except (ValueError, AttributeError):
        return iso_str


@app.route("/health", methods=["GET"])
def health():
    return "ok", 200


@app.route("/webhook", methods=["POST"])
def webhook():
    phone = (request.form.get("From") or "").replace("whatsapp:", "")
    button_payload = (request.form.get("ButtonPayload") or "").strip().lower()
    body = button_payload or (request.form.get("Body") or "").strip().lower()

    resp = MessagingResponse()
    status_code = KEYWORD_MAP.get(body)

    if status_code is None:
        resp.message(f"Sorry, I didn't understand '{body or '(empty)'}'.\n\n{HELP_TEXT}")
        return Response(str(resp), mimetype="text/xml")

    ts = TeamSnapClient()

    # Find the member whose phone matches the sender
    number_records = ts._items(
        ts._get("/member_phone_numbers/search", params={"team_id": ts.team_id})
    )
    member_id = next(
        (n["member_id"] for n in number_records
         if _normalize_phone(str(n.get("phone_number", ""))) == phone),
        None,
    )

    if not member_id:
        resp.message("We couldn't find your number in TeamSnap. Make sure your phone number is saved in your TeamSnap profile, then try again.")
        return Response(str(resp), mimetype="text/xml")

    # Update all upcoming games where they haven't replied yet
    events = ts.get_upcoming_events(days_ahead=DAYS_AHEAD, games_only=GAMES_ONLY)
    updated, failed = [], []

    for event in events:
        avails = ts.get_availabilities(event["id"])
        for a in avails:
            if a["member_id"] == member_id and a.get("status_code") is None:
                label = f"{event.get('name', 'Game')} ({_format_date(event.get('start_date', ''))})"
                try:
                    ts.update_availability(a["id"], status_code)
                    updated.append(label)
                    print(f"[webhook] {phone} → {body} → availability {a['id']} set to {status_code}")
                except Exception as e:
                    print(f"[webhook] ERROR {a['id']}: {e}")
                    failed.append(label)

    if not updated and not failed:
        resp.message("You've already marked your availability for all upcoming games. Thanks!")
        return Response(str(resp), mimetype="text/xml")

    status_labels = {1: "YES ✅", 2: "MAYBE 🤔", 0: "NOT GOING ❌"}
    lines = []
    if updated:
        lines.append(
            f"Got it! Marked you as *{status_labels[status_code]}* for: "
            f"{', '.join(updated)}. TeamSnap has been updated."
        )
    if failed:
        lines.append(f"Could not update: {', '.join(failed)} — please update TeamSnap directly.")

    resp.message("\n".join(lines))
    return Response(str(resp), mimetype="text/xml")


if __name__ == "__main__":
    app.run(debug=True, port=5000)

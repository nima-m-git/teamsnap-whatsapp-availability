"""
Flask webhook to receive WhatsApp replies and update TeamSnap availability.

Setup:
  1. flask --app webhook run --port 5000
  2. Expose publicly:  ngrok http 5000
  3. In Twilio sandbox settings, set "When a message comes in" to:
       https://<your-ngrok-subdomain>.ngrok.io/webhook

Handles:
  "yes" / "y"    → status_code 1 (going)
  "no"  / "n"    → status_code 0 (not going)
  "maybe"        → status_code 2 (maybe)
"""

import json
import os
from datetime import datetime, timezone
from flask import Flask, request, Response, jsonify
from dotenv import load_dotenv
from twilio.twiml.messaging_response import MessagingResponse
from teamsnap_client import TeamSnapClient

load_dotenv(override=True)

app = Flask(__name__)

PENDING_FILE = os.path.join(os.path.dirname(__file__), "pending_responses.json")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")


@app.route("/pending", methods=["POST"])
def update_pending():
    """Receive pending responses from notify.py and save to disk."""
    if WEBHOOK_SECRET and request.headers.get("X-Secret") != WEBHOOK_SECRET:
        return jsonify({"error": "unauthorized"}), 401
    data = request.get_json(force=True)
    if not isinstance(data, dict):
        return jsonify({"error": "expected a JSON object"}), 400
    existing = {}
    if os.path.exists(PENDING_FILE):
        with open(PENDING_FILE) as f:
            existing = json.load(f)
    existing.update(data)
    with open(PENDING_FILE, "w") as f:
        json.dump(existing, f, indent=2)
    print(f"[pending] Updated {len(data)} entr{'y' if len(data)==1 else 'ies'}, total {len(existing)}")
    return jsonify({"ok": True, "total": len(existing)})

KEYWORD_MAP = {
    "yes": 1, "y": 1,
    "no": 0,  "n": 0,
    "maybe": 2,
}

HELP_TEXT = "Reply *YES*, *NO*, or *MAYBE* to update your availability."


def format_date(iso_str: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%A %-d %B")
    except (ValueError, AttributeError):
        return iso_str


@app.route("/webhook", methods=["POST"])
def webhook():
    from_raw = request.form.get("From") or ""          # "whatsapp:+16476480451"
    phone = from_raw.replace("whatsapp:", "")

    # Prefer ButtonPayload (set in quick-reply template) over free-text Body
    button_payload = (request.form.get("ButtonPayload") or "").strip().lower()
    body = button_payload or (request.form.get("Body") or "").strip().lower()

    resp = MessagingResponse()
    status_code = KEYWORD_MAP.get(body)

    if status_code is None:
        display = body or "(empty)"
        resp.message(f"Sorry, I didn't understand '{display}'.\n\n{HELP_TEXT}")
        return Response(str(resp), mimetype="text/xml")

    if not os.path.exists(PENDING_FILE):
        resp.message("No pending availability requests found for your number.")
        return Response(str(resp), mimetype="text/xml")

    with open(PENDING_FILE) as f:
        pending = json.load(f)

    entries = pending.get(phone)
    if not entries:
        resp.message("No pending availability requests found for your number.")
        return Response(str(resp), mimetype="text/xml")

    client = TeamSnapClient()
    updated, failed = [], []

    for entry in entries:
        avail_id = entry.get("availability_id")
        label = f"{entry.get('event_name', 'Game')} ({format_date(entry.get('event_date', ''))})"
        if not avail_id:
            failed.append(label)
            continue
        try:
            client.update_availability(avail_id, status_code)
            updated.append(label)
            print(f"[webhook] {phone} → {body} → availability {avail_id} set to {status_code}")
        except Exception as e:
            print(f"[webhook] ERROR updating availability {avail_id}: {e}")
            failed.append(label)

    # Remove this player from pending now that they've responded
    del pending[phone]
    with open(PENDING_FILE, "w") as f:
        json.dump(pending, f, indent=2)

    status_labels = {1: "YES ✅", 2: "MAYBE 🤔", 0: "NOT GOING ❌"}
    response_label = status_labels[status_code]

    lines = []
    if updated:
        lines.append(f"Got it! Marked you as *{response_label}* for: {', '.join(updated)}. TeamSnap has been updated.")
    if failed:
        lines.append(f"Could not update: {', '.join(failed)} — please update TeamSnap directly.")

    resp.message("\n".join(lines))
    return Response(str(resp), mimetype="text/xml")


if __name__ == "__main__":
    app.run(debug=True, port=5000)

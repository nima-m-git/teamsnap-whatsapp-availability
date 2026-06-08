"""
One-time script to create the WhatsApp quick-reply buttons template in Twilio.

Run once:
  python setup_twilio_template.py

It prints the Content SID — add it to your .env as TWILIO_CONTENT_SID=<sid>.
notify.py will then use the buttons template instead of plain text.

Note: on the sandbox this lets you test interactive messages.
For production you'll need to submit the template to Meta for approval via
the Twilio console (Messaging → Content Template Builder → Submit for WhatsApp approval).
"""

import os
import json
import requests
from requests.auth import HTTPBasicAuth
from dotenv import load_dotenv

load_dotenv(override=True)

ACCOUNT_SID = os.environ["TWILIO_ACCOUNT_SID"]
AUTH_TOKEN = os.environ["TWILIO_AUTH_TOKEN"]
TEAM_NAME = os.getenv("TEAM_NAME", "")


def main():
    body = (
        "Hi {{1}}.\n\n"
        "Reminder: you haven't marked your availability for {{2}} on {{3}}.\n\n"
        "Location: {{4}}\n\n"
        "Reply below to update your availability."
    )

    payload = {
        "friendly_name": "availability_reminder",
        "language": "en",
        "variables": {
            "1": "Player",
            "2": f"Game {TEAM_NAME} vs. Opponent" if TEAM_NAME else "Game vs. Opponent",
            "3": "Saturday 9 May at 9:00 PM",
            "4": "Greenwood Park, 123 Main St, Toronto",
        },
        "types": {
            "twilio/quick-reply": {
                "body": body,
                "actions": [
                    {"title": "YES",   "id": "yes"},
                    {"title": "NO",    "id": "no"},
                    {"title": "MAYBE", "id": "maybe"},
                ],
            }
        },
    }

    r = requests.post(
        "https://content.twilio.com/v1/Content",
        auth=HTTPBasicAuth(ACCOUNT_SID, AUTH_TOKEN),
        json=payload,
    )

    if not r.ok:
        print(f"Error {r.status_code}: {r.text}")
        return

    sid = r.json().get("sid")
    print(f"\nTemplate created successfully.")
    print(f"\nAdd this to your .env:\n\n  TWILIO_CONTENT_SID={sid}\n")
    print("Then re-run notify.py — messages will include YES / NO / MAYBE buttons.")
    print("\nTo submit for WhatsApp production approval, go to:")
    print("  Twilio Console → Messaging → Content Template Builder → find this template → Submit for WhatsApp approval")


if __name__ == "__main__":
    main()

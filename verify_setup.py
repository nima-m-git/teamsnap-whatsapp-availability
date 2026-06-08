"""
Sanity-check script — no messages sent.

Prints upcoming games, roster, and per-game availability so you can verify
status codes and phone number formats before running notify.py.

Usage:
  cp .env.example .env   # fill in credentials
  python verify_setup.py
"""

import os
from dotenv import load_dotenv
from teamsnap_client import TeamSnapClient

load_dotenv(override=True)


def main():
    client = TeamSnapClient()
    days_ahead = int(os.getenv("DAYS_AHEAD", "7"))
    games_only = os.getenv("GAMES_ONLY", "true").lower() != "false"

    # ------------------------------------------------------------------ team
    print(f"\n=== Team ID: {client.team_id} ===")

    # ------------------------------------------------------------------ members
    members = client.get_members()
    print(f"\n--- Roster ({len(members)} members) ---")
    if members:
        print(f"  [member fields]: {sorted(members[0].keys())}")
    for m in members:
        print(f"  [{m.get('id')}] {m.get('first_name')} {m.get('last_name')}")

    # ------------------------------------------------------------------ phone numbers (sample first 3)
    print(f"\n--- Phone number sample (first 3 members) ---")
    for m in members[:3]:
        mid = m.get("id")
        raw_numbers = client.get_phone_numbers(mid)
        e164 = client.get_e164_phone(mid)
        print(f"  {m.get('first_name')} {m.get('last_name')}: raw={raw_numbers} → e164={e164}")

    # ------------------------------------------------------------------ events
    events = client.get_upcoming_events(days_ahead=days_ahead, games_only=games_only)
    print(f"\n--- Upcoming {'games' if games_only else 'events'} in next {days_ahead} days ({len(events)} found) ---")
    for e in events:
        print(f"  [{e.get('id')}] {e.get('name') or 'Game'} @ {e.get('start_date')}")
    if events:
        print(f"  [event fields]: {sorted(events[0].keys())}")

    # ------------------------------------------------------------------ availabilities
    for event in events:
        eid = event.get("id")
        ename = event.get("name") or f"Event {eid}"
        avail = client.get_availabilities(eid)
        print(f"\n  Availability for '{ename}' (event {eid}):")
        status_labels = {0: "no response", 1: "yes", 2: "maybe", 3: "no"}
        for a in avail:
            mid = a.get("member_id")
            member = next((m for m in members if m.get("id") == mid), {})
            name = f"{member.get('first_name', '?')} {member.get('last_name', '')}"
            code = a.get("status_code")
            label = status_labels.get(code, f"unknown({code})")
            print(f"    {name}: status_code={code} ({label})")

    # ------------------------------------------------------------------ non-responders
    print(f"\n--- Non-responders per game ---")
    for event in events:
        eid = event.get("id")
        ename = event.get("name") or f"Event {eid}"
        non_responders = client.get_non_responders(eid)
        print(f"  '{ename}': {len(non_responders)} non-responders")
        for m in non_responders:
            e164 = client.get_e164_phone(m.get("id"))
            print(f"    - {m.get('first_name')} {m.get('last_name')} → {e164 or 'NO PHONE'}")

    print("\n=== verify_setup.py complete ===\n")


if __name__ == "__main__":
    main()

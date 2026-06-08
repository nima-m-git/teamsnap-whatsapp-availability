"""
Lists all players whose availability status_code is None for upcoming games.
Intended for coaching staff review — no messages sent.

Usage:
  python review_none_players.py
"""

import os
from dotenv import load_dotenv
from teamsnap_client import TeamSnapClient

load_dotenv(override=True)


def main():
    client = TeamSnapClient()
    days_ahead = int(os.getenv("DAYS_AHEAD", "7"))
    games_only = os.getenv("GAMES_ONLY", "true").lower() != "false"

    members = client.get_members()
    members_by_id = {m["id"]: m for m in members}

    events = client.get_upcoming_events(days_ahead=days_ahead, games_only=games_only)
    print(f"\nUpcoming {'games' if games_only else 'events'} in next {days_ahead} days: {len(events)}\n")

    for event in events:
        eid = event.get("id")
        ename = event.get("name") or f"Event {eid}"
        start = event.get("start_date", "")
        availabilities = client.get_availabilities(eid)

        none_member_ids = [
            a["member_id"] for a in availabilities if a.get("status_code") is None
        ]

        print(f"{'='*70}")
        print(f"Game : {ename}")
        print(f"Date : {start}")
        print(f"Players with status_code=None: {len(none_member_ids)}")
        print(f"{'='*70}\n")

        for mid in none_member_ids:
            m = members_by_id.get(mid, {})
            name = f"{m.get('first_name', '?')} {m.get('last_name', '')}"
            print(f"  {name}")


if __name__ == "__main__":
    main()

"""
Print every player's availability for a specific game date.

Usage:
    python3 game_availability.py           # defaults to most-recently-passed game
    python3 game_availability.py 2026-05-09
"""

import sys
from datetime import datetime, timezone
from dotenv import load_dotenv
from teamsnap_client import TeamSnapClient

load_dotenv(override=True)

STATUS_LABEL = {
    1:    "✅ Going",
    2:    "🤔 Maybe",
    0:    "❌ Not Going",
    None: "💬 Haven't Replied",
}
PRINT_ORDER = [1, 2, 0, None]  # Going, Maybe, Not Going, Haven't Replied


def find_game_on_date(events: list[dict], target_date: str) -> dict | None:
    """Return the first game whose start_date matches YYYY-MM-DD."""
    for event in events:
        start_raw = event.get("start_date") or ""
        if start_raw.startswith(target_date):
            return event
    return None


def find_closest_upcoming_game(events: list[dict]) -> dict | None:
    now = datetime.now(timezone.utc)
    upcoming = []
    for event in events:
        start_raw = event.get("start_date") or ""
        try:
            start = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if start > now:
            upcoming.append((start, event))
    if not upcoming:
        return None
    upcoming.sort(key=lambda x: x[0])
    return upcoming[0][1]


def main() -> None:
    target_date = sys.argv[1] if len(sys.argv) > 1 else None

    ts = TeamSnapClient()
    events = ts.get_events(games_only=True)
    members = ts.get_members()

    # Build member lookup: id → name (all members, not just flagged players)
    players = {
        m["id"]: f"{m.get('first_name', '')} {m.get('last_name', '')}".strip()
        for m in members
    }

    # Find the target game
    if target_date:
        game = find_game_on_date(events, target_date)
        if not game:
            print(f"No game found on {target_date}.")
            sys.exit(1)
    else:
        game = find_closest_upcoming_game(events)
        if not game:
            print("No upcoming games found.")
            sys.exit(1)

    # Game details
    start_raw = game.get("start_date", "")
    try:
        start_dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
        date_label = start_dt.strftime("%A %-d %B %Y at %-I:%M %p")
    except ValueError:
        date_label = start_raw

    opponent = (game.get("opponent_name") or "").strip()
    game_label = f"vs. {opponent}" if opponent else game.get("name", "Game")

    print(f"\n{game_label} — {date_label}")
    print("=" * 50)

    # Fetch availabilities
    availabilities = ts.get_availabilities(game["id"])

    avail_by_member = {a["member_id"]: a.get("status_code") for a in availabilities}

    # Group players by status — use a defaultdict to absorb any unexpected codes
    from collections import defaultdict
    groups: dict[int, list[str]] = defaultdict(list)
    for mid, name in players.items():
        status = avail_by_member.get(mid, None)
        groups[status].append(name)

    # Print known statuses in order, then any unexpected ones at the end
    known = set(PRINT_ORDER)
    unknown_codes = sorted(c for c in groups if c not in known)

    for status in PRINT_ORDER + unknown_codes:
        names = sorted(groups[status])
        if not names:
            continue
        label = STATUS_LABEL.get(status, f"Unknown (code {status})")
        print(f"\n{label} ({len(names)})")
        for name in names:
            print(f"  {name}")

    total = len(players)
    responded = sum(len(groups[s]) for s in [1, 2, 3])
    print(f"\n{responded}/{total} members responded.\n")


if __name__ == "__main__":
    main()

"""
For a given game date, find players whose availability status_code is None,
cross-reference against current_players.csv, and set them to status_code=0
("no response") if they are marked as a current player.

Usage:
    python3 fix_none_status.py 2026-05-09           # live run
    python3 fix_none_status.py 2026-05-09 --dry-run # preview only
"""

import csv
import sys
from datetime import datetime, timezone
from dotenv import load_dotenv
from teamsnap_client import TeamSnapClient

load_dotenv(override=True)

CSV_FILE = "current_players.csv"
DRY_RUN = "--dry-run" in sys.argv


def load_csv_players(path: str) -> tuple[set[str], set[str]]:
    """Return (current_names, all_names) as lowercased sets from the CSV."""
    current, all_names = set(), set()
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        for i, row in enumerate(reader):
            if i == 0:
                continue  # skip header
            if len(row) < 2:
                continue
            name = row[0].strip().lower()
            if not name:
                continue
            all_names.add(name)
            if row[1].strip().upper() == "TRUE":
                current.add(name)
    return current, all_names


def find_game_on_date(events: list[dict], target_date: str) -> dict | None:
    for event in events:
        start_raw = event.get("start_date") or ""
        if start_raw.startswith(target_date):
            return event
    return None


def main() -> None:
    date_args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not date_args:
        print("Usage: python3 fix_none_status.py YYYY-MM-DD [--dry-run]")
        sys.exit(1)
    target_date = date_args[0]

    current_players, all_csv_players = load_csv_players(CSV_FILE)
    print(f"Loaded {len(current_players)} current / {len(all_csv_players)} total player(s) from {CSV_FILE}")

    ts = TeamSnapClient()
    members = ts.get_members()
    members_by_id = {m["id"]: m for m in members}

    events = ts.get_events(games_only=True)
    game = find_game_on_date(events, target_date)
    if not game:
        print(f"No game found on {target_date}.")
        sys.exit(1)

    start_raw = game.get("start_date", "")
    try:
        start_dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
        date_label = start_dt.strftime("%A %-d %B %Y at %-I:%M %p")
    except ValueError:
        date_label = start_raw

    opponent = (game.get("opponent_name") or "").strip()
    game_label = f"vs. {opponent}" if opponent else game.get("name", "Game")
    print(f"Game: {game_label} — {date_label}")
    print(f"{'=' * 50}")

    # Get availabilities and isolate None-status records
    availabilities = ts.get_availabilities(game["id"])
    none_avails = [a for a in availabilities if a.get("status_code") is None]
    print(f"\n{len(none_avails)} player(s) with status_code=None\n")

    updated = skipped_not_current = errors = 0

    for avail in none_avails:
        mid = avail.get("member_id")
        member = members_by_id.get(mid, {})
        full_name = f"{member.get('first_name', '')} {member.get('last_name', '')}".strip()
        key = full_name.lower()

        if key in current_players:
            is_current = True
        elif key in all_csv_players:
            print(f"  SKIP   {full_name} — marked not current")
            skipped_not_current += 1
            continue
        else:
            print(f"  SKIP   {full_name} — not found in CSV")
            skipped_not_current += 1
            continue

        # Matched as current player — proceed
        avail_id = avail.get("id")
        if DRY_RUN:
            print(f"  [DRY]  {full_name} → status_code=0 (no response)")
            updated += 1
            continue

        try:
            ts.update_availability(avail_id, 0)
            print(f"  UPDATE {full_name} → status_code=0 (no response)")
            updated += 1
        except Exception as e:
            print(f"  ERROR  {full_name}: {e}")
            errors += 1

    print(f"\nDone — {updated} updated, {skipped_not_current} skipped, {errors} errors.")


if __name__ == "__main__":
    main()

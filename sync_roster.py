"""
Sync TeamSnap roster status from current_players.csv.

For each player in the CSV:
  TRUE  → set is_non_player=False  (confirmed current player)
  FALSE → set is_non_player=True   (not current — hides from roster/notifications)

Players NOT in the CSV are left untouched.

Usage:
    python3 sync_roster.py            # live run
    python3 sync_roster.py --dry-run  # preview only
"""

import csv
import os
import sys
from dotenv import load_dotenv
from teamsnap_client import TeamSnapClient

load_dotenv(override=True)

CSV_FILE = os.path.join(os.path.dirname(__file__), "current_players.csv")
DRY_RUN = "--dry-run" in sys.argv


def load_csv(path: str) -> dict[str, bool]:
    """Return {lowercased_name: is_current} for every row in the CSV."""
    result = {}
    with open(path, newline="", encoding="utf-8") as f:
        for i, row in enumerate(csv.reader(f)):
            if i == 0 or len(row) < 2:
                continue
            name = row[0].strip().lower()
            flag = row[1].strip().upper() == "TRUE"
            if name:
                result[name] = flag
    return result


def main() -> None:
    csv_players = load_csv(CSV_FILE)
    true_count  = sum(1 for v in csv_players.values() if v)
    false_count = sum(1 for v in csv_players.values() if not v)
    print(f"CSV: {true_count} current, {false_count} not current, {len(csv_players)} total\n")

    ts = TeamSnapClient()
    members = ts.get_members()
    member_by_name = {
        f"{m.get('first_name', '')} {m.get('last_name', '')}".strip().lower(): m
        for m in members
    }

    set_player = set_non_player = skipped = errors = 0

    for csv_name, is_current in csv_players.items():
        member = member_by_name.get(csv_name)
        if not member:
            print(f"  SKIP  '{csv_name}' — not found in TeamSnap roster")
            skipped += 1
            continue

        mid = member["id"]
        full_name = f"{member.get('first_name')} {member.get('last_name')}"
        current_flag = member.get("is_non_player", False)
        desired_flag = not is_current  # is_non_player is the inverse of is_current

        if current_flag == desired_flag:
            status = "player" if is_current else "non-player"
            print(f"  OK    {full_name} — already marked as {status}")
            continue

        action = "player ✓" if is_current else "non-player ✗"
        if DRY_RUN:
            print(f"  [DRY] {full_name} → {action}")
            if is_current:
                set_player += 1
            else:
                set_non_player += 1
            continue

        try:
            ts.update_member(mid, {"is_non_player": desired_flag})
            print(f"  SET   {full_name} → {action}")
            if is_current:
                set_player += 1
            else:
                set_non_player += 1
        except Exception as e:
            print(f"  ERROR {full_name}: {e}")
            errors += 1

    print(f"\nDone — {set_player} set as player, {set_non_player} set as non-player, "
          f"{skipped} not found, {errors} errors.")


if __name__ == "__main__":
    main()

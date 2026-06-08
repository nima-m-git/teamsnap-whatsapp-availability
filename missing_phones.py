"""
Find player members with no phone number and write them to phones.csv,
ready to be filled in and passed to import_phones.py.
"""

import csv
import os
from dotenv import load_dotenv
from teamsnap_client import TeamSnapClient

load_dotenv(override=True)

OUT_FILE = os.path.join(os.path.dirname(__file__), "phones.csv")


def main() -> None:
    ts = TeamSnapClient()
    members = ts.get_members()

    # Only care about players (skip managers, coaches, non-players)
    players = [m for m in members if not m.get("is_non_player")]

    missing = []
    for player in players:
        mid = player.get("id")
        phone = ts.get_e164_phone(mid)
        if not phone:
            name = f"{player.get('first_name', '')} {player.get('last_name', '')}".strip()
            missing.append(name)

    if not missing:
        print("All players have a phone number on file.")
        return

    missing.sort()
    with open(OUT_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Name", "Phone"])
        for name in missing:
            writer.writerow([name, ""])

    print(f"{len(missing)} player(s) written to phones.csv — fill in the Phone column then run:")
    print(f"  python3 import_phones.py phones.csv")


if __name__ == "__main__":
    main()

"""
Bulk-load phone numbers from a CSV file into TeamSnap member profiles.

CSV format (no header required, but accepted):
    First Last, +16471234567
    First Last, 6471234567

Run:
    python3 import_phones.py phones.csv          # live run
    python3 import_phones.py phones.csv --dry-run # preview only
"""

import csv
import os
import re
import sys
from difflib import get_close_matches
from dotenv import load_dotenv
from teamsnap_client import TeamSnapClient

load_dotenv(override=True)

DRY_RUN = "--dry-run" in sys.argv


def normalise_phone(raw: str, country_code: str = None) -> str | None:
    """Return E.164 form of a phone number string, or None if unparseable."""
    if country_code is None:
        country_code = os.getenv("COUNTRY_CODE", "1")
    raw = raw.strip()
    if raw.startswith("+"):
        digits = re.sub(r"\D", "", raw)
        return f"+{digits}" if len(digits) >= 7 else None
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return None
    if digits.startswith(country_code) and len(digits) > len(country_code) + 6:
        return f"+{digits}"
    if digits.startswith("0"):
        digits = digits[1:]
    return f"+{country_code}{digits}"


def build_name_index(members: list[dict]) -> dict[str, dict]:
    """Map lowercase 'first last' → member dict."""
    return {
        f"{m.get('first_name', '')} {m.get('last_name', '')}".strip().lower(): m
        for m in members
    }


def load_csv(path: str) -> list[tuple[str, str]]:
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        for i, row in enumerate(reader, start=1):
            if not row or len(row) < 2:
                print(f"  [WARN] line {i} skipped (expected 'Name, Phone'): {row}")
                continue
            name = row[0].strip()
            phone = row[1].strip()
            # Skip header-like rows
            if name.lower() in ("name", "full name", "player"):
                continue
            rows.append((name, phone))
    return rows


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1].startswith("--"):
        print("Usage: python3 import_phones.py phones.csv [--dry-run]")
        sys.exit(1)

    csv_path = sys.argv[1]
    if not os.path.exists(csv_path):
        print(f"File not found: {csv_path}")
        sys.exit(1)

    rows = load_csv(csv_path)
    if not rows:
        print("No rows found in CSV.")
        sys.exit(0)

    ts = TeamSnapClient()

    # Confirm who the token belongs to
    try:
        me = ts._get("/me")
        me_items = ts._items(me)
        if me_items:
            m = me_items[0]
            print(f"Token belongs to: {m.get('first_name')} {m.get('last_name')} (id={m.get('id')})")
    except Exception as e:
        print(f"[WARN] Could not fetch /me: {e}")

    members = ts.get_members()
    players = [m for m in members if not m.get("is_non_player")]
    index = build_name_index(players)
    all_names = list(index.keys())

    print(f"{'[DRY RUN] ' if DRY_RUN else ''}Processing {len(rows)} row(s) from {csv_path}\n")

    ok = skipped = errors = 0

    DEACTIVATE_VALUES = {"quit", "left", "retired"}
    NO_PHONE_VALUES = {"n/a", "na", "none"}

    for name_raw, phone_raw in rows:
        phone_clean = phone_raw.strip()
        if not phone_clean:
            continue  # no number yet — silently skip

        # No phone on file — skip without changing their player status
        if phone_clean.lower() in NO_PHONE_VALUES:
            print(f"  SKIP  '{name_raw}' — no phone on file")
            skipped += 1
            continue

        key = name_raw.lower()
        member = index.get(key)

        if member is None:
            # Try fuzzy match
            close = get_close_matches(key, all_names, n=1, cutoff=0.75)
            if close:
                member = index[close[0]]
                matched_name = f"{member.get('first_name')} {member.get('last_name')}"
                print(f"  FUZZY '{name_raw}' → matched '{matched_name}'")
            else:
                print(f"  SKIP  '{name_raw}' — no matching member found on TeamSnap")
                skipped += 1
                continue

        mid = member.get("id")
        full_name = f"{member.get('first_name')} {member.get('last_name')}"

        # Mark as non-player only if they explicitly quit
        if phone_clean.lower() in DEACTIVATE_VALUES:
            if DRY_RUN:
                print(f"  [DRY] DEACTIVATE {full_name} (phone='{phone_clean}')")
            else:
                try:
                    ts.update_member(mid, {"is_non_player": True})
                    print(f"  DEACTIVATE {full_name} (phone='{phone_clean}')")
                    ok += 1
                except Exception as e:
                    body = getattr(getattr(e, "response", None), "text", "")
                    print(f"  ERROR  {full_name}: {e}{(' — ' + body) if body else ''}")
                    errors += 1
            continue

        phone = normalise_phone(phone_clean)
        if not phone:
            print(f"  SKIP  '{name_raw}' — could not parse phone '{phone_clean}'")
            skipped += 1
            continue

        # Check for existing phone numbers
        existing = ts.get_phone_numbers(mid)

        if DRY_RUN:
            action = "UPDATE" if existing else "ADD"
            print(f"  [DRY] {action:6} {full_name} → {phone}")
            ok += 1
            continue

        try:
            if existing:
                pid = existing[0].get("id")
                ts.update_phone_number(pid, phone)
                print(f"  UPDATE {full_name} → {phone}")
            else:
                ts.add_phone_number(mid, phone)
                print(f"  ADD    {full_name} → {phone}")
            ok += 1
        except Exception as e:
            body = getattr(getattr(e, "response", None), "text", "")
            print(f"  ERROR  {full_name}: {e}{(' — ' + body) if body else ''}")
            errors += 1

    print(f"\nDone — {ok} updated, {skipped} skipped, {errors} errors.")


if __name__ == "__main__":
    main()

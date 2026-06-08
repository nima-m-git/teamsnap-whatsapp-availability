"""TeamSnap APIv3 (Collection+JSON) wrapper."""

import os
import re
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import dotenv_values

BASE_URL = "https://apiv3.teamsnap.com/v3"
TOKEN_URL = "https://auth.teamsnap.com/oauth/token"
ENV_FILE = Path(__file__).parent / ".env"


def _update_env_token(access_token: str) -> None:
    """Overwrite TEAMSNAP_ACCESS_TOKEN in .env with a fresh value."""
    if not ENV_FILE.exists():
        return
    text = ENV_FILE.read_text()
    text = re.sub(r"(?m)^TEAMSNAP_ACCESS_TOKEN=.*$", f"TEAMSNAP_ACCESS_TOKEN={access_token}", text)
    ENV_FILE.write_text(text)


class TeamSnapClient:
    def __init__(self, access_token: str = None, team_id: int = None):
        self.token = access_token or os.environ["TEAMSNAP_ACCESS_TOKEN"]
        self.team_id = int(team_id or os.environ["TEAMSNAP_TEAM_ID"])
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {self.token}"})

    # ------------------------------------------------------------------
    # Token refresh
    # ------------------------------------------------------------------

    def _refresh_token(self) -> bool:
        """Use the refresh token to obtain a new access token. Returns True on success."""
        # Read directly from .env so we always get the latest values, even if
        # load_dotenv() was called before these keys were written.
        env = dotenv_values(ENV_FILE) if ENV_FILE.exists() else {}
        refresh_token = env.get("TEAMSNAP_REFRESH_TOKEN") or os.getenv("TEAMSNAP_REFRESH_TOKEN")
        client_id     = env.get("TEAMSNAP_CLIENT_ID")     or os.getenv("TEAMSNAP_CLIENT_ID")
        client_secret = env.get("TEAMSNAP_CLIENT_SECRET") or os.getenv("TEAMSNAP_CLIENT_SECRET")

        if not all([refresh_token, client_id, client_secret]):
            print("[auth] Cannot refresh token — TEAMSNAP_REFRESH_TOKEN / CLIENT_ID / CLIENT_SECRET "
                  "not found. Run python3 get_token.py to re-authorise.")
            return False

        r = requests.post(TOKEN_URL, data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
        })
        if not r.ok:
            print(f"[auth] Token refresh failed: {r.status_code} {r.text}")
            return False

        new_token = r.json().get("access_token")
        if not new_token:
            print("[auth] Token refresh response contained no access_token.")
            return False

        self.token = new_token
        os.environ["TEAMSNAP_ACCESS_TOKEN"] = new_token
        self.session.headers.update({"Authorization": f"Bearer {new_token}"})
        _update_env_token(new_token)
        print("[auth] Access token refreshed and saved to .env.")
        return True

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get(self, path: str, params: dict = None) -> dict:
        url = f"{BASE_URL}{path}"
        r = self.session.get(url, params=params)
        if r.status_code == 401 and self._refresh_token():
            r = self.session.get(url, params=params)
        r.raise_for_status()
        return r.json()

    @staticmethod
    def _items(response: dict) -> list[dict]:
        """Extract the flat list of item dicts from a Collection+JSON response."""
        collection = response.get("collection", {})
        items = []
        for item in collection.get("items", []):
            obj = {}
            for datum in item.get("data", []):
                obj[datum["name"]] = datum["value"]
            items.append(obj)
        return items

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def get_events(self, games_only: bool = True) -> list[dict]:
        """Return events for the team, optionally filtered to games only."""
        data = self._get("/events/search", params={"team_id": self.team_id})
        events = self._items(data)
        if games_only:
            events = [e for e in events if e.get("is_game")]
        return events

    def get_upcoming_events(self, days_ahead: int = 7, games_only: bool = True) -> list[dict]:
        """Return events whose start_date falls within the next `days_ahead` days."""
        now = datetime.now(timezone.utc)
        events = self.get_events(games_only=games_only)
        upcoming = []
        for event in events:
            start_raw = event.get("start_date") or event.get("formatted_start_date_time")
            if not start_raw:
                continue
            try:
                # TeamSnap returns ISO-8601 strings
                start = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
                if start.tzinfo is None:
                    start = start.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            delta = (start - now).total_seconds()
            if 0 <= delta <= days_ahead * 86400:
                upcoming.append(event)
        return upcoming

    # ------------------------------------------------------------------
    # Members
    # ------------------------------------------------------------------

    def get_members(self) -> list[dict]:
        data = self._get("/members/search", params={"team_id": self.team_id})
        return self._items(data)

    # ------------------------------------------------------------------
    # Availabilities
    # ------------------------------------------------------------------

    def get_location(self, location_id: int) -> dict:
        """Return a location record by ID (cached per client instance)."""
        if not hasattr(self, "_location_cache"):
            self._location_cache = {}
        if location_id not in self._location_cache:
            data = self._get(f"/locations/{location_id}")
            items = self._items(data)
            self._location_cache[location_id] = items[0] if items else {}
        return self._location_cache[location_id]

    def get_availabilities(self, event_id: int) -> list[dict]:
        data = self._get("/availabilities/search", params={"team_id": self.team_id, "event_id": event_id})
        return self._items(data)

    def update_availability(self, availability_id: int, status_code: int) -> None:
        """Set a player's availability status_code (1=yes, 2=maybe, 3=no)."""
        url = f"{BASE_URL}/availabilities/{availability_id}"
        body = {"template": {"data": [{"name": "status_code", "value": status_code}]}}
        r = self.session.put(url, headers={"Content-Type": "application/vnd.collection+json"}, json=body)
        if r.status_code == 401 and self._refresh_token():
            r = self.session.put(url, headers={"Content-Type": "application/vnd.collection+json"}, json=body)
        r.raise_for_status()

    def get_non_responders(self, event_id: int) -> list[dict]:
        """Return player members who haven't replied to an event (status_code is None).

        TeamSnap status codes:
          None = Haven't Replied  ← these get reminders
          0    = Not Going        ← skip, already responded
          1    = Going            ← skip
          2    = Maybe            ← skip

        Only activated, non-manager players are included — this filters out
        old roster entries and players who never accepted their invite.
        """
        availabilities = self.get_availabilities(event_id)
        avail_by_member = {a["member_id"]: a for a in availabilities}

        members = self.get_members()
        result = []
        for m in members:
            if m.get("is_non_player"):
                continue
            if not m.get("is_activated"):
                continue
            mid = m.get("id")
            avail = avail_by_member.get(mid)
            status = avail.get("status_code") if avail else None
            if status is None:
                result.append(m)
        return result

    # ------------------------------------------------------------------
    # Phone numbers
    # ------------------------------------------------------------------

    def get_phone_numbers(self, member_id: int) -> list[dict]:
        data = self._get("/member_phone_numbers/search", params={"member_id": member_id})
        return self._items(data)

    def update_member(self, member_id: int, fields: dict) -> dict:
        """Update writable fields on a member record."""
        url = f"{BASE_URL}/members/{member_id}"
        body = {"template": {"data": [{"name": k, "value": v} for k, v in fields.items()]}}
        r = self.session.put(url, headers={"Content-Type": "application/vnd.collection+json"}, json=body)
        if r.status_code == 401 and self._refresh_token():
            r = self.session.put(url, headers={"Content-Type": "application/vnd.collection+json"}, json=body)
        r.raise_for_status()
        return r.json()

    def add_phone_number(self, member_id: int, phone_number: str) -> dict:
        """Add a new phone number record to a member."""
        url = f"{BASE_URL}/member_phone_numbers"
        headers = {"Content-Type": "application/vnd.collection+json"}
        body = {"template": {"data": [
            {"name": "member_id",    "value": member_id},
            {"name": "phone_number", "value": phone_number},
        ]}}
        r = self.session.post(url, headers=headers, json=body)
        if r.status_code == 401 and self._refresh_token():
            r = self.session.post(url, headers=headers, json=body)
        r.raise_for_status()
        return r.json()

    def update_phone_number(self, phone_number_id: int, phone_number: str) -> dict:
        """Update an existing phone number record by its own ID."""
        url = f"{BASE_URL}/member_phone_numbers/{phone_number_id}"
        headers = {"Content-Type": "application/vnd.collection+json"}
        body = {"template": {"data": [{"name": "phone_number", "value": phone_number}]}}
        r = self.session.patch(url, headers=headers, json=body)
        if r.status_code == 401 and self._refresh_token():
            r = self.session.patch(url, headers=headers, json=body)
        r.raise_for_status()
        return r.json()

    def get_e164_phone(self, member_id: int, country_code: str = None) -> str | None:
        """Return the first phone number for a member in E.164 format, or None."""
        if country_code is None:
            country_code = os.getenv("COUNTRY_CODE", "1")
        numbers = self.get_phone_numbers(member_id)
        if not numbers:
            return None
        raw = str(numbers[0].get("phone_number", ""))
        # If already in E.164 form, normalise and return
        if raw.strip().startswith("+"):
            return f"+{re.sub(r'\D', '', raw)}"
        digits = re.sub(r"\D", "", raw)
        if not digits:
            return None
        # Number already carries the country code (e.g. "1(647)..." → "1647...")
        if digits.startswith(country_code) and len(digits) > len(country_code) + 6:
            return f"+{digits}"
        # Strip leading 0 (some local formats)
        if digits.startswith("0"):
            digits = digits[1:]
        return f"+{country_code}{digits}"

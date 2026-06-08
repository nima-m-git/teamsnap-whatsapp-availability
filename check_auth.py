"""Quick diagnostic — checks token, scopes, and raw availability record format."""

import os
import json
from dotenv import load_dotenv, dotenv_values

load_dotenv(override=True)

ENV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
file_values = dotenv_values(ENV_FILE)
token    = file_values.get("TEAMSNAP_ACCESS_TOKEN", "")
team_id  = os.environ.get("TEAMSNAP_TEAM_ID", "")

import requests
session = requests.Session()
session.headers.update({"Authorization": f"Bearer {token}"})

# 1. Token info / scopes
print("=== Token info ===")
r = session.get("https://auth.teamsnap.com/oauth/token/info")
if r.ok:
    info = r.json()
    print(f"  Scopes     : {info.get('scope', 'n/a')}")
    print(f"  Expires in : {info.get('expires_in', 'n/a')}s")
    print(f"  Resource   : {info.get('resource_owner_id', 'n/a')}")
else:
    print(f"  Could not fetch token info: {r.status_code}")

# 2. Raw availability records for May 9 game
print("\n=== Raw availability sample (first 2 records) ===")
events_r = session.get("https://apiv3.teamsnap.com/v3/events/search", params={"team_id": team_id})
if events_r.ok:
    items = events_r.json().get("collection", {}).get("items", [])
    game = next(
        (i for i in items
         if any(d["name"] == "start_date" and (d.get("value") or "").startswith("2026-05-09")
                for d in i.get("data", []))),
        None
    )
    if game:
        event_id = next((d["value"] for d in game["data"] if d["name"] == "id"), None)
        print(f"  Event id: {event_id}")
        avail_r = session.get(
            "https://apiv3.teamsnap.com/v3/availabilities/search",
            params={"team_id": team_id, "event_id": event_id}
        )
        if avail_r.ok:
            MY_MEMBER_ID = 12630075  # resource_owner_id from token info
            avail_items = avail_r.json().get("collection", {}).get("items", [])
            my_avail    = next((i for i in avail_items if any(
                d["name"] == "member_id" and d["value"] == MY_MEMBER_ID
                for d in i.get("data", []))), None)
            other_avail = next((i for i in avail_items if not any(
                d["name"] == "member_id" and d["value"] == MY_MEMBER_ID
                for d in i.get("data", []))), None)

            def try_update(item, label):
                if not item:
                    print(f"  {label}: no record found")
                    return
                data   = {d["name"]: d["value"] for d in item.get("data", [])}
                href   = item.get("href", "")
                cur    = data.get("status_code")
                # Read full template from the item
                tmpl   = avail_r.json().get("collection", {}).get("template", {}).get("data", [])
                body   = {"template": {"data": [{"name": "status_code", "value": cur}]}}
                r = session.put(href, headers={"Content-Type": "application/vnd.collection+json"}, json=body)
                print(f"  PUT own={label} member={data.get('member_id')} status={cur} → {r.status_code} {r.reason}")
                if not r.ok:
                    print(f"    {r.text[:200]}")

            print("\n=== Write test: own record ===")
            try_update(my_avail, "self")
            print("\n=== Write test: another player's record ===")
            try_update(other_avail, "other")
        else:
            print(f"  Could not fetch availabilities: {avail_r.status_code}")
    else:
        print("  May 9 game not found in events list")
else:
    print(f"  Could not fetch events: {events_r.status_code}")

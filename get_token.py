"""
One-time OAuth2 out-of-band flow to obtain a TeamSnap access + refresh token.
Saves all credentials directly to .env so you never need to touch it manually.

Usage:
  python get_token.py

Steps:
  1. Register an OAuth app at https://auth.teamsnap.com/oauth/applications
     - Redirect URI: urn:ietf:wg:oauth:2.0:oob
  2. Paste your Client ID and Client Secret when prompted.
  3. Visit the authorisation URL printed, approve the app, copy the code.
  4. Paste the code — tokens are written to .env automatically.
"""

import os
import re
import urllib.parse
import requests

AUTH_URL = "https://auth.teamsnap.com/oauth/authorize"
TOKEN_URL = "https://auth.teamsnap.com/oauth/token"
REDIRECT_URI = "urn:ietf:wg:oauth:2.0:oob"
# Always resolve relative to this script's location, regardless of cwd
ENV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")


def update_env(updates: dict[str, str]) -> None:
    """Write or update key=value pairs in .env with a direct file rewrite."""
    print(f"\nWriting to: {ENV_FILE}")

    # Read existing lines (or start fresh)
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE, "r") as f:
            lines = f.readlines()
    else:
        lines = []

    # Replace existing keys in-place, track which ones we still need to add
    remaining = dict(updates)
    new_lines = []
    for line in lines:
        m = re.match(r"^([\w]+)\s*=", line)
        if m and m.group(1) in remaining:
            key = m.group(1)
            new_lines.append(f"{key}={remaining.pop(key)}\n")
            print(f"  Updated  {key}")
        else:
            new_lines.append(line)

    # Append any keys that didn't exist yet
    for key, value in remaining.items():
        new_lines.append(f"{key}={value}\n")
        print(f"  Added    {key}")

    with open(ENV_FILE, "w") as f:
        f.writelines(new_lines)


def main():
    client_id = input("Client ID: ").strip()
    client_secret = input("Client Secret: ").strip()

    params = {
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "read write",
    }
    auth_url = f"{AUTH_URL}?{urllib.parse.urlencode(params)}"
    print(f"\nOpen this URL in your browser and approve the app:\n\n  {auth_url}\n")

    code = input("Paste the authorisation code here: ").strip()

    r = requests.post(TOKEN_URL, data={
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": REDIRECT_URI,
    })
    r.raise_for_status()
    token_data = r.json()

    access_token = token_data.get("access_token")
    refresh_token = token_data.get("refresh_token")

    if not access_token:
        print("Error: no access_token in response:")
        print(token_data)
        return

    print(f"\nToken response fields: {list(token_data.keys())}")

    updates = {
        "TEAMSNAP_ACCESS_TOKEN": access_token,
        "TEAMSNAP_CLIENT_ID": client_id,
        "TEAMSNAP_CLIENT_SECRET": client_secret,
    }
    if refresh_token:
        updates["TEAMSNAP_REFRESH_TOKEN"] = refresh_token

    update_env(updates)
    print(f"\nSuccess! .env updated with new tokens.")
    if refresh_token:
        print("✓ Refresh token saved — access token will renew automatically.")
    else:
        print("✗ No refresh token returned by TeamSnap.")
        if "expires_in" in token_data:
            expires_h = token_data["expires_in"] // 3600
            print(f"  Token expires in {expires_h}h — re-run get_token.py when it does.")
        else:
            print("  No expiry returned either — token is likely long-lived.")


if __name__ == "__main__":
    main()

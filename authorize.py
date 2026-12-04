"""One-time YouTube OAuth authorization.

Run this ONCE (locally, where a browser can open):
    python authorize.py

Prereq: place your OAuth client file from Google Cloud at
    credentials/client_secret.json
(See README section "YouTube upload setup".)

It opens a browser, you approve access to YOUR channel, and it saves a refresh
token to credentials/token.json. After that, uploads run unattended forever
(the refresh token auto-renews).
"""
from google_auth_oauthlib.flow import InstalledAppFlow

from src import config
from src.youtube_upload import SCOPES


def main():
    if not config.CLIENT_SECRET.exists():
        raise SystemExit(
            f"Missing {config.CLIENT_SECRET}.\n"
            "Create an OAuth 'Desktop app' client in Google Cloud Console "
            "(YouTube Data API v3 enabled), download the JSON, and save it there."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(config.CLIENT_SECRET), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    config.TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
    print(f"\n✅ Authorized. Token saved to {config.TOKEN_FILE}")
    print("   You can now run `python daily.py` with upload enabled.")


if __name__ == "__main__":
    main()

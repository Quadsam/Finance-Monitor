from pathlib import Path
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
SECRETS_DIR = Path("secrets")
CREDENTIALS_FILE = SECRETS_DIR / "credentials.json"
TOKEN_FILE = SECRETS_DIR / "token.json"


def get_gmail_service():
    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_FILE), SCOPES
            )
            creds = flow.run_local_server(port=0)

        SECRETS_DIR.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

    return build("gmail", "v1", credentials=creds)


def main():
    service = get_gmail_service()
    results = (
        service.users()
        .messages()
        .list(userId="me", q="label:Banking", maxResults=5)
        .execute()
    )
    messages = results.get("messages", [])
    if not messages:
        print("No messages found under label:Banking.")
        return

    for msg in messages:
        meta = (
            service.users()
            .messages()
            .get(
                userId="me",
                id=msg["id"],
                format="metadata",
                metadataHeaders=["Date", "From", "Subject"],
            )
            .execute()
        )
        headers = {
            h["name"]: h["value"]
            for h in meta.get("payload", {}).get("headers", [])
        }
        print(
            f"[{headers.get('Date', '?')}] "
            f"{headers.get('From', '?')} — {headers.get('Subject', '?')}"
        )


if __name__ == "__main__":
    main()
"""Connecting a business's Gmail with Google sign-in (OAuth), one mailbox per tenant.

Setup (once, in Google Cloud Console - see README "Gmail"):
  enable Gmail API -> OAuth consent screen -> OAuth client ID (type "Desktop app")
  -> download the JSON to  secrets/gmail_client_secret.json

The token Google returns is encrypted (TOKEN_ENCRYPTION_KEY in .env) before it is
saved in the gmail_accounts table. In the cloud this key would live in Secret Manager.
"""

import json
import os
from pathlib import Path

from cryptography.fernet import Fernet
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from ..config import ROOT
from ..db.models import GmailAccount, Tenant
from ..db.session import tenant_session

# send = send the questions email; modify = read replies and add a label to them.
SCOPES = ["https://www.googleapis.com/auth/gmail.send",
          "https://www.googleapis.com/auth/gmail.modify"]
CLIENT_SECRET = Path(os.getenv("GMAIL_CLIENT_SECRET_FILE", ROOT / "secrets" / "gmail_client_secret.json"))


def _fernet() -> Fernet:
    key = os.getenv("TOKEN_ENCRYPTION_KEY")
    if not key:  # first use on this computer: create a key and remember it in .env
        key = Fernet.generate_key().decode()
        with open(ROOT / ".env", "a", encoding="utf-8") as f:
            f.write("\n# Encrypts saved Gmail tokens. Keep secret; losing it means reconnecting Gmail.\n"
                    f"TOKEN_ENCRYPTION_KEY={key}\n")
        os.environ["TOKEN_ENCRYPTION_KEY"] = key
    return Fernet(key.encode())


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def connect_gmail(tenant_id) -> str:
    """Opens Google sign-in in the browser; saves the mailbox for this business."""
    if not CLIENT_SECRET.exists():
        raise RuntimeError(
            f"Missing {CLIENT_SECRET}. Create an OAuth client (Desktop app) in Google Cloud "
            "Console and save its JSON there. See README section 'Gmail'.")
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    email = build("gmail", "v1", credentials=creds, cache_discovery=False) \
        .users().getProfile(userId="me").execute()["emailAddress"]
    with tenant_session(tenant_id) as s:
        tenant = s.query(Tenant).one()
        account = s.query(GmailAccount).one_or_none() or GmailAccount(tenant_id=tenant.id)
        account.email = email
        account.token_encrypted = encrypt(creds.to_json())
        s.add(account)
    return email


def connected_email(tenant_id) -> str | None:
    with tenant_session(tenant_id) as s:
        account = s.query(GmailAccount).one_or_none()
        return account.email if account else None


def disconnect_gmail(tenant_id) -> None:
    with tenant_session(tenant_id) as s:
        s.query(GmailAccount).delete()


def gmail_service(tenant_id):
    """Gmail API client for this business (refreshes and re-saves the token if needed)."""
    with tenant_session(tenant_id) as s:
        account = s.query(GmailAccount).one_or_none()
        if account is None:
            raise RuntimeError("Gmail is not connected for this business yet.")
        creds = Credentials.from_authorized_user_info(json.loads(decrypt(account.token_encrypted)),
                                                      SCOPES)
        if not creds.valid and creds.refresh_token:
            creds.refresh(Request())
            account.token_encrypted = encrypt(creds.to_json())
        email = account.email
    return build("gmail", "v1", credentials=creds, cache_discovery=False), email

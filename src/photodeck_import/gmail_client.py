import os

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from .config import CREDENTIALS_FILE, SCOPES, TOKEN_FILE
from .utils import get_logger


LOGGER = get_logger()


def build_gmail_service():
    creds = None

    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            LOGGER.info("[AUTH] Token expired, refreshing...")
            creds.refresh(Request())
        else:
            LOGGER.info("[AUTH] No token found, opening browser for authorization...")
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(creds.to_json())
        LOGGER.info("[AUTH] token.json saved")

    return build("gmail", "v1", credentials=creds)


def get_label_id(service, label_name: str) -> str:
    labels = service.users().labels().list(userId="me").execute().get("labels", [])
    for lb in labels:
        if lb.get("name") == label_name:
            return lb.get("id")
    raise RuntimeError(f'Label not found: "{label_name}"')

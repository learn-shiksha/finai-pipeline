"""Loads token.json and returns an authorized requests session for the YouTube API."""
import net_ipv4  # noqa: F401
import warnings

import settings

warnings.filterwarnings("ignore", category=FutureWarning)
SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube"]


class AuthExpired(Exception):
    pass


def get_session():
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import AuthorizedSession, Request
    from google.oauth2.credentials import Credentials

    token = settings.BASE_DIR / "token.json"
    if not token.exists():
        raise AuthExpired("token.json missing - run auth_test.py")
    creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    if not creds.valid:
        try:
            creds.refresh(Request())
            token.write_text(creds.to_json())
        except RefreshError as e:
            raise AuthExpired("YouTube login expired - delete token.json and run auth_test.py") from e
    return AuthorizedSession(creds)

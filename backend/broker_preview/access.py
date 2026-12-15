"""Personal use needs an interactive terminal. Never load keys from the app or env."""
import getpass
import re
import secrets
import sys
import warnings
from dataclasses import dataclass, field

HOST = "127.0.0.1"
PORT = 8765
ORIGIN = f"http://{HOST}:{PORT}"
CALLBACK_PATH = "/kite/callback"
CALLBACK = ORIGIN + CALLBACK_PATH


@dataclass(frozen=True, repr=False)
class Personal:
    key: str
    secret: str
    owner: str
    unlock: str = field(default_factory=lambda: secrets.token_urlsafe(16))

    def __post_init__(self):
        if not (
            re.fullmatch(r"[A-Za-z0-9_-]{6,128}", self.key)
            and re.fullmatch(r"[A-Za-z0-9_-]{8,256}", self.secret)
            and re.fullmatch(r"[A-Z0-9]{5,16}", self.owner)
        ):
            raise ValueError("Check the Kite app details and client ID. No connection was made.")


def authorize(personal: bool) -> Personal | None:
    if not personal:
        return None
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError("Personal mode requires a private, interactive terminal.")
    print(
        f"""
Private Zerodha comparison • {CALLBACK}
Continue only after the India-only data path and personal use have been reviewed.
Use your own account, a dedicated Kite Personal app and an approved private
device in India. No shared computer, recording, sync, tunnel or remote access.
The token may permit trading. P-Insight only exchanges it and reads holdings.
This is a temporary comparison. No portfolio will be saved.
"""
    )
    if (
        input("Confirm all conditions with INDIA PERSONAL or press Return to cancel: ")
        != "INDIA PERSONAL"
    ):
        raise ValueError("Personal mode cancelled.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return Personal(
                key=getpass.getpass("Kite app API key (hidden): "),
                secret=getpass.getpass("Kite app API secret (hidden): "),
                owner=getpass.getpass("Expected Kite client ID (hidden): ").upper(),
            )
        except getpass.GetPassWarning:
            raise ValueError("Hidden input unavailable. Use a private terminal.") from None

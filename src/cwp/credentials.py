"""Windows generic credentials, scoped to the signed-in user and pilot guild."""

import os
from getpass import getpass


def credential(guild, action, token=None):
    import pywintypes
    import win32cred

    name = f"CWP Historical Archive/Discord/{guild}"
    kind = win32cred.CRED_TYPE_GENERIC
    try:
        if action == "save":
            win32cred.CredWrite(
                {
                    "Type": kind,
                    "TargetName": name,
                    "UserName": "Discord bot",
                    "CredentialBlob": token,
                    "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
                },
                0,
            )
        elif action == "forget":
            win32cred.CredDelete(name, kind, 0)
        else:
            blob = win32cred.CredRead(name, kind, 0)["CredentialBlob"]
            return blob if isinstance(blob, str) else blob.decode("utf-16-le")
    except pywintypes.error as exc:
        if exc.winerror != 1168 or action == "save":
            raise SystemExit(
                "Windows Credential Manager unavailable. Check your Windows session."
            ) from None


def get_token(guild, save=False):
    token = None
    if not save:
        token = os.getenv("CWP_BOT_TOKEN")
        if not token and os.name == "nt":
            token = credential(guild, "read")
    if not token:
        token = getpass("Dedicated test bot token (hidden): ").strip()
    if not token:
        raise SystemExit("Bot token required.")
    return token

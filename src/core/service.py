"""Credentials stay in the Windows user context and out of child environments."""
from pathlib import Path
import os
import re
import win32crypt
import pywintypes
from freefall.config import Config

DATA=Path(os.environ["LOCALAPPDATA"])/"CueTern"
TOKEN_IN_TASK=re.compile(r"sk-[a-z0-9_-]{16,}|gh[pousr]_[a-z0-9]{30,}|github_pat_[a-z0-9_]{40,}",re.I)


def credential():
    try:
        raw=(DATA/"key.dpapi").read_bytes()
        if len(raw)>4096:
            return None
        value=win32crypt.CryptUnprotectData(raw,None,None,None,1)[1].decode("utf-8")
        return value if re.fullmatch(r"sk-[A-Za-z0-9_-]{16,240}",value) else None
    except (OSError,ValueError,pywintypes.error):
        return None


class PanelConfig(Config):
    def api_key(self, vendor):
        return credential() if vendor=="deepseek" else None

    def base_url_unchecked(self, vendor):
        if vendor == "deepseek":
            return "https://api.deepseek.com"
        return super().base_url_unchecked(vendor)

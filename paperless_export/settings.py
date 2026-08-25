"""Zugangsdaten und Pfade aus der Umgebung bzw. .env."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    paperless_url: str
    paperless_token: str
    nextcloud_url: str
    nextcloud_user: str
    nextcloud_password: str
    nextcloud_base_path: str

    @classmethod
    def load(cls) -> "Settings":
        load_dotenv()
        return cls(
            paperless_url=os.getenv("PAPERLESS_URL", "").strip(),
            paperless_token=os.getenv("PAPERLESS_TOKEN", "").strip(),
            nextcloud_url=os.getenv("NEXTCLOUD_URL", "").strip(),
            nextcloud_user=os.getenv("NEXTCLOUD_USER", "").strip(),
            nextcloud_password=os.getenv("NEXTCLOUD_PASSWORD", "").strip(),
            nextcloud_base_path=os.getenv("NEXTCLOUD_BASE_PATH", "/").strip(),
        )

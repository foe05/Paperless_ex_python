"""Ausgabe in ein lokales Verzeichnis -- fuer Probelaeufe und als Fallback."""

from __future__ import annotations

import logging
from pathlib import Path

from .base import SinkError, normalize

log = logging.getLogger(__name__)


class LocalSink:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()

    def put(self, remote_path: str, data: bytes) -> str:
        target = self.root / normalize(remote_path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        except OSError as exc:
            raise SinkError(f"Schreiben nach {target} fehlgeschlagen: {exc}") from exc
        log.debug("%s geschrieben (%d Bytes)", target, len(data))
        return str(target)

    def describe(self) -> str:
        return f"lokal: {self.root}"

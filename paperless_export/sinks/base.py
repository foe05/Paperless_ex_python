"""Gemeinsame Schnittstelle der Ausgabeziele."""

from __future__ import annotations

from typing import Protocol


class SinkError(RuntimeError):
    pass


class Sink(Protocol):
    def put(self, remote_path: str, data: bytes) -> str:
        """Legt data unter remote_path ab und liefert eine Ortsangabe zurueck."""

    def describe(self) -> str:
        """Kurzbeschreibung fuer die Log-Ausgabe."""


def normalize(path: str) -> str:
    """Vereinheitlicht Pfade zu 'a/b/c' ohne fuehrenden oder doppelten Slash."""
    parts = [p for p in str(path).replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise SinkError(f"Pfad darf kein '..' enthalten: {path}")
    return "/".join(parts)

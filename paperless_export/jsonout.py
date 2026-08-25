"""Maschinenlesbare Zusammenfassung eines Laufs -- fuer n8n und andere Automaten.

Auf stdout landet genau ein JSON-Dokument; die menschliche Ausgabe geht in dem
Fall nach stderr. So kann ein Automat die Ausgabe direkt weiterverarbeiten,
ohne deutschen Fliesstext zu parsen.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

from .checks.rules import Finding
from .config import ReportConfig
from .run import RunResult

SCHEMA_VERSION = 1

# Zustaende, die ein Report am Ende eines Laufs haben kann.
STATUS_OK = "ok"
STATUS_LEER = "leer"
STATUS_KONTROLLE_OK = "kontrolle_bestanden"
STATUS_KONTROLLE_ROT = "kontrolle_fehlgeschlagen"
STATUS_FEHLER = "fehler"


def _zahl(wert: Any) -> Any:
    if isinstance(wert, Decimal):
        return float(wert)
    return wert


def status_of(cfg: ReportConfig, result: RunResult | None) -> str:
    if result is None:
        return STATUS_FEHLER
    if cfg.expect_empty:
        return STATUS_KONTROLLE_ROT if result.documents else STATUS_KONTROLLE_OK
    return STATUS_OK if result.documents else STATUS_LEER


def _finding(f: Finding) -> dict:
    return {
        "index": f.index,
        "document_id": f.doc_id,
        "level": f.level,
        "title": f.title,
        "message": f.message,
    }


def report_payload(
    cfg: ReportConfig,
    result: RunResult | None,
    *,
    fehler: str | None = None,
) -> dict:
    eintrag: dict[str, Any] = {
        "slug": cfg.slug,
        "name": cfg.name,
        "currency": cfg.currency,
        "is_control": cfg.expect_empty,
        "status": status_of(cfg, result),
        "config": str(cfg.source_path) if cfg.source_path else None,
    }
    if fehler:
        eintrag["error"] = fehler
    if result is None:
        eintrag.update(documents=0, totals={}, findings={"error": 0, "warning": 0},
                       findings_detail=[], missing_tags=[], files=[])
        return eintrag

    eintrag.update(
        documents=len(result.documents),
        document_ids=[d.id for d in result.documents],
        totals={k: _zahl(v) for k, v in result.totals.items()},
        findings={"error": result.error_count, "warning": result.warning_count},
        findings_detail=[_finding(f) for f in result.findings],
        missing_tags=sorted(set(result.missing_tags)),
        failed_downloads=[{"document_id": i, "reason": r} for i, r in result.failed_downloads],
        files=list(result.uploaded),
    )
    if result.pdf is not None:
        eintrag["pdf_bytes"] = len(result.pdf)
    if result.excel is not None:
        eintrag["excel_bytes"] = len(result.excel)
    return eintrag


def run_payload(
    *,
    command: str,
    config_paths: Sequence[Path],
    eintraege: Sequence[dict],
    exit_code: int,
    started: dt.datetime,
    sink: str | None = None,
) -> dict:
    """Fasst die Report-Eintraege zu einem Lauf-Dokument zusammen."""
    kontrollen = [e for e in eintraege if e.get("is_control")]
    return {
        "schema_version": SCHEMA_VERSION,
        "command": command,
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": dt.datetime.now().isoformat(timespec="seconds"),
        "config": [str(p) for p in config_paths],
        "sink": sink,
        "exit_code": exit_code,
        "ok": exit_code == 0,
        "summary": {
            "reports": len(eintraege),
            "documents": sum(e.get("documents", 0) for e in eintraege),
            "errors": sum(e.get("findings", {}).get("error", 0) for e in eintraege),
            "warnings": sum(e.get("findings", {}).get("warning", 0) for e in eintraege),
            "controls": len(kontrollen),
            "controls_failed": sum(1 for e in kontrollen
                                   if e["status"] == STATUS_KONTROLLE_ROT),
            "files": sum(len(e.get("files", [])) for e in eintraege),
            "reports_failed": sum(1 for e in eintraege if e["status"] == STATUS_FEHLER),
        },
        "reports": list(eintraege),
    }

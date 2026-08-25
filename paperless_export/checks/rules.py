"""Plausibilitaetspruefungen ueber die ausgewaehlten Belege."""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Sequence

from ..config import ReportConfig
from ..paperless.model import Document, Money, parse_date

LEVELS = ("warning", "error")


@dataclass(frozen=True)
class Finding:
    index: int          # laufende Nummer des Belegs im Report
    doc_id: int
    level: str          # warning | error
    title: str          # Belegtitel, fuer die Lesbarkeit im Protokoll
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] #{self.index} (ID {self.doc_id}) {self.title}: {self.message}"


def _amount(value) -> Decimal | None:
    if isinstance(value, Money):
        return value.amount
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return Decimal(str(value))
    return None


def _check_required(cfg: ReportConfig, doc: Document) -> list[Finding]:
    missing = [name for name in cfg.checks.required_fields if not doc.has_field(name)]
    if not missing:
        return []
    return [Finding(doc.index, doc.id, "error", doc.title,
                    f"Pflichtfeld(er) leer: {', '.join(missing)}")]


def _check_currency(cfg: ReportConfig, doc: Document) -> list[Finding]:
    expected = cfg.checks.currency_must_be
    if not expected:
        return []
    actual = doc.currency
    if actual and actual.upper() != expected.upper():
        return [Finding(doc.index, doc.id, "warning", doc.title,
                        f"Waehrung {actual} statt {expected} -- der Beleg bleibt aus allen Summen ausgenommen")]
    return []


def _check_sum(cfg: ReportConfig, doc: Document) -> list[Finding]:
    sc = cfg.checks.sum_check
    if not sc:
        return []
    netto = _amount(doc.field(sc.netto))
    tax = _amount(doc.field(sc.tax))
    gross = _amount(doc.field(sc.gross))
    if netto is None or tax is None or gross is None:
        return []  # fehlende Werte meldet bereits required_fields
    diff = (netto + tax) - gross
    if abs(diff) > Decimal(str(cfg.checks.tolerance)):
        return [Finding(doc.index, doc.id, "error", doc.title,
                        f"{sc.netto} {netto} + {sc.tax} {tax} = {netto + tax}, "
                        f"aber {sc.gross} {gross} (Differenz {diff})")]
    return []


def _check_period(cfg: ReportConfig, doc: Document) -> list[Finding]:
    if not cfg.checks.date_within_period:
        return []
    start = parse_date(cfg.select.created_after)
    end = parse_date(cfg.select.created_before)
    created = doc.created
    if created is None:
        return [Finding(doc.index, doc.id, "warning", doc.title, "Kein Belegdatum gesetzt")]
    if start and created < start:
        return [Finding(doc.index, doc.id, "warning", doc.title,
                        f"Belegdatum {created:%d.%m.%Y} liegt vor dem Zeitraum ab {start:%d.%m.%Y}")]
    if end and created > end:
        return [Finding(doc.index, doc.id, "warning", doc.title,
                        f"Belegdatum {created:%d.%m.%Y} liegt nach dem Zeitraum bis {end:%d.%m.%Y}")]
    return []


def _check_date_matches(cfg: ReportConfig, doc: Document) -> list[Finding]:
    """Belegdatum gegen das Ausstellungsdatum halten.

    Ein abweichendes Jahr ist praktisch immer ein Vertipper (2004 statt 2024) und
    wiegt deshalb schwerer als ein paar Tage Versatz.
    """
    dm = cfg.checks.date_matches
    if not dm:
        return []
    feldwert = doc.field(dm.field)
    ausstellung = doc.created
    if not isinstance(feldwert, dt.date) or ausstellung is None:
        return []

    versatz = (feldwert - ausstellung).days

    # Ein abweichendes Jahr wiegt immer schwer -- es verschiebt den Beleg in eine
    # andere Steuerperiode. Das gilt auch dann, wenn der Versatz in Tagen klein
    # ist und sonst in der Toleranz laege.
    if feldwert.year != ausstellung.year:
        grund = ("vermutlich ein Tippfehler" if abs(versatz) > 31
                 else "Grenzfall um den Jahreswechsel")
        return [Finding(doc.index, doc.id, "error", doc.title,
                        f"{dm.field} {feldwert:%d.%m.%Y} faellt in ein anderes Jahr als das "
                        f"Ausstellungsdatum {ausstellung:%d.%m.%Y} ({grund})")]

    if abs(versatz) <= dm.tolerance_days:
        return []
    return [Finding(doc.index, doc.id, "warning", doc.title,
                    f"{dm.field} {feldwert:%d.%m.%Y} weicht um {versatz:+d} Tage vom "
                    f"Ausstellungsdatum {ausstellung:%d.%m.%Y} ab")]


def _check_expectation(cfg: ReportConfig, docs: Sequence[Document]) -> list[Finding]:
    """Kontrollreports: Diese Auswahl soll leer sein."""
    if not cfg.expect_empty or not docs:
        return []
    ids = ", ".join(str(d.id) for d in docs[:20])
    if len(docs) > 20:
        ids += " …"
    return [Finding(0, 0, "error", cfg.name,
                    f"Kontrolle fehlgeschlagen: {len(docs)} Dokument(e) gefunden, "
                    f"erwartet war eine leere Auswahl (IDs: {ids})")]


def _check_duplicates(cfg: ReportConfig, docs: Sequence[Document]) -> list[Finding]:
    keys = cfg.checks.duplicate_by
    if not keys:
        return []
    buckets: dict[tuple, list[Document]] = defaultdict(list)
    for d in docs:
        values = tuple(str(d.field(k) or "") for k in keys)
        if not any(values):  # alles leer -> keine sinnvolle Aussage
            continue
        buckets[values].append(d)

    findings = []
    for values, members in buckets.items():
        if len(members) < 2:
            continue
        combo = ", ".join(f"{k}={v}" for k, v in zip(keys, values) if v)
        others = ", ".join(str(m.id) for m in members)
        for d in members:
            findings.append(Finding(d.index, d.id, "warning", d.title,
                                    f"Moegliche Dublette ({combo}) -- betroffene IDs: {others}"))
    return findings


def run_checks(cfg: ReportConfig, docs: Sequence[Document]) -> list[Finding]:
    findings: list[Finding] = []
    for doc in docs:
        findings += _check_required(cfg, doc)
        findings += _check_currency(cfg, doc)
        findings += _check_sum(cfg, doc)
        findings += _check_period(cfg, doc)
        findings += _check_date_matches(cfg, doc)
    findings += _check_duplicates(cfg, docs)
    findings += _check_expectation(cfg, docs)
    # Fehler zuerst, danach nach Belegnummer
    findings.sort(key=lambda f: (f.level != "error", f.index))
    return findings


def should_fail(cfg: ReportConfig, findings: Sequence[Finding]) -> bool:
    """Ob der Lauf abgebrochen werden soll.

    Ein verletzter Kontrollreport zaehlt immer -- er ist ja eigens dafuer da.
    """
    if cfg.expect_empty and any(f.index == 0 and "Kontrolle fehlgeschlagen" in f.message
                                for f in findings):
        return True
    mode = cfg.checks.fail_on
    if mode == "none":
        return False
    if mode == "error":
        return any(f.level == "error" for f in findings)
    return bool(findings)

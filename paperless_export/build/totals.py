"""Summenbildung ueber die Belege -- waehrungsbewusst."""

from __future__ import annotations

from decimal import Decimal
from typing import Sequence

from ..config import ReportConfig
from ..paperless.model import Document, Money


def numeric(value) -> Decimal | None:
    """Zahlenwert einer Zelle, egal ob Money, float oder int."""
    if isinstance(value, Money):
        return value.amount
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    return None


def foreign_currency_docs(cfg: ReportConfig, docs: Sequence[Document]) -> list[Document]:
    """Belege, deren Waehrung von der Report-Waehrung abweicht."""
    out = []
    for d in docs:
        cur = d.currency
        if cur and cur.upper() != cfg.currency.upper():
            out.append(d)
    return out


def compute_totals(cfg: ReportConfig, docs: Sequence[Document]) -> dict[str, Decimal]:
    """Summen je als 'total' markierter Spalte.

    Belege in Fremdwaehrung bleiben aussen vor -- eine Summe aus EUR und USD
    waere schlicht falsch. Der Check 'currency_must_be' macht sie sichtbar.
    """
    foreign = {id(d) for d in foreign_currency_docs(cfg, docs)}
    totals: dict[str, Decimal] = {}
    for col in cfg.columns:
        if not col.total:
            continue
        acc = Decimal("0")
        for d in docs:
            if id(d) in foreign:
                continue
            value = numeric(d.value(col.source))
            if value is not None:
                acc += value
        totals[col.header] = acc
    return totals

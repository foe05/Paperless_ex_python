"""Ein Paperless-Dokument, angereichert um aufgeloeste Stammdaten und Custom Fields."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from .client import CustomFieldDef

# Paperless speichert Geldbetraege als "EUR123.45" -- je nach Herkunft aber auch
# ohne Waehrungspraefix ("123.45") oder als Zahl. Beides muss hier ankommen.
_MONEY_RE = re.compile(r"^\s*(?P<cur>[A-Za-z]{3})?\s*(?P<amt>-?[\d.,]+)\s*$")


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str | None = None

    def __str__(self) -> str:
        return f"{self.currency + ' ' if self.currency else ''}{self.amount}"


def parse_money(value: Any) -> Money | None:
    """Parst Paperless-Monetary-Werte in Betrag + optionale Waehrung."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float, Decimal)):
        return Money(Decimal(str(value)))

    m = _MONEY_RE.match(str(value))
    if not m:
        return None

    amt = m.group("amt")
    # "1.234,56" -> deutsches Format; "1,234.56" -> englisches; "1234,56" -> Komma dezimal
    if "," in amt and "." in amt:
        if amt.rfind(",") > amt.rfind("."):
            amt = amt.replace(".", "").replace(",", ".")
        else:
            amt = amt.replace(",", "")
    elif "," in amt:
        amt = amt.replace(",", ".")

    try:
        return Money(Decimal(amt), (m.group("cur") or "").upper() or None)
    except InvalidOperation:
        return None


def parse_date(value: Any) -> dt.date | None:
    if not value:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = str(value)
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S"):
        try:
            parsed = dt.datetime.strptime(text[:26] if "%z" in fmt else text[:19], fmt)
            return parsed.date()
        except ValueError:
            continue
    # ISO-Strings mit Zeitzone kommen in mehreren Auspraegungen vor
    try:
        return dt.datetime.fromisoformat(text).date()
    except ValueError:
        return None


@dataclass
class Document:
    """Ein Beleg mit allem, was Report und PDF brauchen."""

    raw: dict[str, Any]
    field_defs: dict[int, CustomFieldDef]
    correspondents: dict[int, str] = field(default_factory=dict)
    document_types: dict[int, str] = field(default_factory=dict)
    tag_names: dict[int, str] = field(default_factory=dict)
    base_url: str = ""

    # vom Build-Lauf nachgetragen
    index: int = 0
    start_page: int | None = None
    page_count: int | None = None

    # -- Basisdaten ---------------------------------------------------------

    @property
    def id(self) -> int:
        return int(self.raw["id"])

    @property
    def title(self) -> str:
        return str(self.raw.get("title") or f"Dokument {self.id}")

    @property
    def created(self) -> dt.date | None:
        return parse_date(self.raw.get("created_date") or self.raw.get("created"))

    @property
    def added(self) -> dt.date | None:
        return parse_date(self.raw.get("added"))

    @property
    def correspondent(self) -> str:
        return self.correspondents.get(self.raw.get("correspondent"), "")

    @property
    def document_type(self) -> str:
        return self.document_types.get(self.raw.get("document_type"), "")

    @property
    def tags(self) -> list[str]:
        return [self.tag_names.get(t, str(t)) for t in self.raw.get("tags") or []]

    @property
    def filename(self) -> str:
        return str(self.raw.get("original_file_name") or self.raw.get("archived_file_name") or "")

    @property
    def link(self) -> str:
        return f"{self.base_url}/documents/{self.id}/details"

    # -- Custom Fields ------------------------------------------------------

    @property
    def _by_field_id(self) -> dict[int, Any]:
        return {c["field"]: c.get("value") for c in self.raw.get("custom_fields") or []}

    def _def_by_name(self, name: str) -> CustomFieldDef | None:
        for d in self.field_defs.values():
            if d.name == name:
                return d
        return None

    def field_raw(self, name: str) -> Any:
        d = self._def_by_name(name)
        return None if d is None else self._by_field_id.get(d.id)

    def field(self, name: str) -> Any:
        """Aufgeloester Wert: Select-IDs werden zu Labels, Monetary zu Money, Datum zu date."""
        d = self._def_by_name(name)
        if d is None:
            return None
        value = self._by_field_id.get(d.id)
        if value is None or value == "":
            return None
        if d.data_type == "select":
            return d.select_options.get(str(value), str(value))
        if d.data_type == "monetary":
            return parse_money(value)
        if d.data_type == "date":
            return parse_date(value)
        if d.data_type == "boolean":
            return bool(value)
        if d.data_type in ("float", "integer"):
            try:
                return float(value) if d.data_type == "float" else int(value)
            except (TypeError, ValueError):
                return value
        return value

    def has_field(self, name: str) -> bool:
        """True, wenn das Feld existiert und einen nicht-leeren Wert traegt."""
        return self.field(name) is not None

    @property
    def currency(self) -> str | None:
        """Waehrung des Belegs -- aus einem Monetary-Feld oder einem Waehrungs-Textfeld."""
        for d in self.field_defs.values():
            if d.data_type == "monetary":
                money = self.field(d.name)
                if isinstance(money, Money) and money.currency:
                    return money.currency
        for name in ("Währung", "Waehrung", "Currency"):
            value = self.field_raw(name)
            if value:
                return str(value).upper()
        return None

    # -- Spaltenzugriff -----------------------------------------------------

    def value(self, source: str) -> Any:
        """Wert fuer eine Spalten-Quelle aus der Config."""
        if source.startswith("field:"):
            return self.field(source[len("field:") :].strip())
        return {
            "index": self.index,
            "id": self.id,
            "title": self.title,
            "created": self.created,
            "added": self.added,
            "correspondent": self.correspondent,
            "document_type": self.document_type,
            "tags": ", ".join(self.tags),
            "page": self.start_page,
            "pages": self.page_count,
            "link": self.link,
            "filename": self.filename,
        }.get(source)


def build_documents(
    raws: list[dict],
    *,
    field_defs: list[CustomFieldDef],
    correspondents: dict[int, str],
    document_types: dict[int, str],
    tag_names: dict[int, str],
    base_url: str,
) -> list[Document]:
    defs = {d.id: d for d in field_defs}
    docs = [
        Document(
            raw=r,
            field_defs=defs,
            correspondents=correspondents,
            document_types=document_types,
            tag_names=tag_names,
            base_url=base_url,
        )
        for r in raws
    ]
    for i, d in enumerate(docs, start=1):
        d.index = i
    return docs

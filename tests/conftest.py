"""Testbausteine: Dokumente und Configs ohne laufende Paperless-Instanz."""

from __future__ import annotations

import pytest

from paperless_export.config import ReportConfig
from paperless_export.paperless.client import CustomFieldDef
from paperless_export.paperless.model import build_documents

FIELD_DEFS = [
    CustomFieldDef(4, "Rechnungsnummer", "string", {}),
    CustomFieldDef(5, "Rechnungsdatum", "date", {}),
    CustomFieldDef(7, "Sender", "string", {}),
    CustomFieldDef(10, "Netto", "monetary", {}),
    CustomFieldDef(11, "USt-Betrag", "monetary", {}),
    CustomFieldDef(12, "Brutto", "monetary", {}),
    CustomFieldDef(13, "USt-Satz (%)", "float", {}),
    CustomFieldDef(15, "Belegart", "select", {
        "select_options": [
            {"id": "invin", "label": "Eingangsrechnung"},
            {"id": "invout", "label": "Ausgangsrechnung"},
        ]
    }),
    CustomFieldDef(17, "Reverse Charge", "boolean", {}),
]


def make_raw(doc_id: int, *, title="Beleg", created="2025-03-01", fields: dict | None = None,
             tags=(65,), correspondent=1, document_type=1) -> dict:
    return {
        "id": doc_id,
        "title": title,
        "created_date": created,
        "added": f"{created}T10:00:00+01:00",
        "correspondent": correspondent,
        "document_type": document_type,
        "tags": list(tags),
        "original_file_name": f"{doc_id}.pdf",
        "custom_fields": [{"field": fid, "value": v} for fid, v in (fields or {}).items()],
    }


def make_docs(raws):
    return build_documents(
        raws,
        field_defs=FIELD_DEFS,
        correspondents={1: "Lieferant GmbH", 2: "Kunde AG"},
        document_types={1: "Rechnung"},
        tag_names={65: "Jahr2025", 20: "2025"},
        base_url="https://paperless.example.org",
    )


BASE_CONFIG = {
    "name": "Testreport",
    "slug": "test",
    "currency": "EUR",
    "select": {"tags_all": ["Jahr2025"]},
    "group_by": "field:Belegart",
    "columns": [
        {"header": "Nr.", "source": "index", "type": "int", "width": 6},
        {"header": "Seite", "source": "page", "type": "int"},
        {"header": "Datum", "source": "field:Rechnungsdatum", "type": "date"},
        {"header": "Belegart", "source": "field:Belegart"},
        {"header": "Netto", "source": "field:Netto", "type": "money", "total": True},
        {"header": "USt", "source": "field:USt-Betrag", "type": "money", "total": True},
        {"header": "Brutto", "source": "field:Brutto", "type": "money", "total": True},
        {"header": "Link", "source": "link", "type": "link"},
    ],
    "checks": {
        "required_fields": ["Rechnungsdatum", "Netto"],
        "currency_must_be": "EUR",
        "sum_check": True,
        "duplicate_by": ["Rechnungsnummer", "Sender"],
    },
}


@pytest.fixture
def cfg() -> ReportConfig:
    return ReportConfig.parse(BASE_CONFIG)

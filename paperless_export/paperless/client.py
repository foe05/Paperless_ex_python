"""Schmaler Client fuer die Paperless-ngx REST-API."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Iterator

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger(__name__)

PAGE_SIZE = 100

# Paperless versioniert die API ueber den Accept-Header. Aeltere Versionen
# werden von neueren Servern mit 406 abgelehnt; 9 ist die aelteste, die
# Paperless-ngx 3.x noch akzeptiert.
API_VERSION = 9


class PaperlessError(RuntimeError):
    pass


@dataclass(frozen=True)
class CustomFieldDef:
    """Definition eines Custom Fields, wie Paperless sie unter /api/custom_fields/ fuehrt."""

    id: int
    name: str
    data_type: str
    extra_data: dict[str, Any]

    @property
    def select_options(self) -> dict[str, str]:
        """Bei data_type 'select': Mapping von Options-ID auf Label."""
        options = self.extra_data.get("select_options") or []
        return {str(o["id"]): o["label"] for o in options if isinstance(o, dict) and "id" in o}


class PaperlessClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout: int = 30,
        verify: bool = True,
        api_version: int = API_VERSION,
    ):
        if not base_url:
            raise PaperlessError("PAPERLESS_URL ist nicht gesetzt")
        if not token:
            raise PaperlessError("PAPERLESS_TOKEN ist nicht gesetzt")

        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

        self.session = requests.Session()
        self.session.verify = verify
        self.session.headers.update(
            {
                "Authorization": f"Token {token}",
                "Accept": f"application/json; version={api_version}",
                "User-Agent": "paperless-export/0.1",
            }
        )
        retry = Retry(
            total=4,
            backoff_factor=1.0,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET", "HEAD"),
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.session.mount("http://", HTTPAdapter(max_retries=retry))

    # -- HTTP ---------------------------------------------------------------

    def _get(self, path: str, params: dict[str, Any] | None = None) -> requests.Response:
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        resp = self.session.get(url, params=params, timeout=self.timeout)
        if resp.status_code == 401:
            raise PaperlessError("Paperless lehnt den Token ab (401). Token gueltig?")
        if resp.status_code == 403:
            raise PaperlessError("Keine Berechtigung (403). Hat der Token-Nutzer Leserechte?")
        if resp.status_code == 406:
            raise PaperlessError(
                f"Server akzeptiert API-Version {API_VERSION} nicht (406). "
                f"Er meldet maximal Version {resp.headers.get('X-Api-Version', '?')}."
            )
        resp.raise_for_status()
        return resp

    def paginate(self, path: str, params: dict[str, Any] | None = None) -> Iterator[dict]:
        """Laeuft ueber alle Seiten einer Listen-Endpoint und liefert die Ergebnisse einzeln."""
        params = {**(params or {}), "page_size": PAGE_SIZE}
        url: str | None = path
        while url:
            payload = self._get(url, params=params).json()
            yield from payload.get("results", [])
            url = payload.get("next")
            params = None  # 'next' traegt die Query bereits

    # -- Stammdaten ---------------------------------------------------------

    def tags(self) -> list[dict]:
        return list(self.paginate("/api/tags/"))

    def custom_fields(self) -> list[CustomFieldDef]:
        return [
            CustomFieldDef(
                id=f["id"],
                name=f["name"],
                data_type=f.get("data_type", ""),
                extra_data=f.get("extra_data") or {},
            )
            for f in self.paginate("/api/custom_fields/")
        ]

    def correspondents(self) -> list[dict]:
        return list(self.paginate("/api/correspondents/"))

    def document_types(self) -> list[dict]:
        return list(self.paginate("/api/document_types/"))

    def status(self) -> dict:
        """Versions- und Instanzinfos; dient auch als Verbindungstest."""
        resp = self._get("/api/ui_settings/")
        data = resp.json()
        return {
            "version": resp.headers.get("X-Version", "?"),
            "api_version": resp.headers.get("X-Api-Version", "?"),
            "user": (data.get("user") or {}).get("username", "?"),
        }

    # -- Dokumente ----------------------------------------------------------

    def documents(self, **filters: Any) -> Iterator[dict]:
        """Dokumente anhand der Paperless-Filter (tags__id__all, created__date__gte, ...)."""
        params = {k: v for k, v in filters.items() if v is not None}
        for key in ("tags__id__all", "tags__id__none", "tags__id__in"):
            if isinstance(params.get(key), (list, tuple, set)):
                params[key] = ",".join(str(v) for v in params[key])
        return self.paginate("/api/documents/", params)

    def download(self, doc_id: int, *, original: bool = False) -> bytes:
        """Laedt das Archiv-PDF (Default) oder die Originaldatei."""
        suffix = "?original=true" if original else ""
        return self._get(f"/api/documents/{doc_id}/download/{suffix}").content

    def document_url(self, doc_id: int) -> str:
        """Deep-Link in die Paperless-Oberflaeche, fuer Hyperlinks im Excel-Report."""
        return f"{self.base_url}/documents/{doc_id}/details"

"""Upload nach Nextcloud ueber WebDAV."""

from __future__ import annotations

import logging
from urllib.parse import quote

import requests
from requests.auth import HTTPBasicAuth

from .base import SinkError, normalize

log = logging.getLogger(__name__)


class NextcloudSink:
    """Legt Dateien unter <base_path> im Nutzerverzeichnis ab.

    Nextcloud legt keine Zwischenverzeichnisse an, deshalb wird jede Ebene
    einzeln per MKCOL angelegt (405 = existiert bereits, das ist in Ordnung).
    """

    def __init__(
        self,
        url: str,
        user: str,
        password: str,
        base_path: str = "/",
        *,
        timeout: int = 120,
        verify: bool = True,
    ):
        if not url:
            raise SinkError("NEXTCLOUD_URL ist nicht gesetzt")
        if not user:
            raise SinkError("NEXTCLOUD_USER ist nicht gesetzt")
        if not password:
            raise SinkError("NEXTCLOUD_PASSWORD ist nicht gesetzt (App-Passwort verwenden)")

        self.url = url.rstrip("/")
        self.user = user
        self.base_path = normalize(base_path)
        self.timeout = timeout
        self.dav_root = f"{self.url}/remote.php/dav/files/{quote(user)}"

        self.session = requests.Session()
        self.session.auth = HTTPBasicAuth(user, password)
        self.session.verify = verify
        self.session.headers.update({"User-Agent": "paperless-export/0.1"})
        self._known_dirs: set[str] = set()

    # -- intern -------------------------------------------------------------

    def _url(self, full_path: str) -> str:
        """URL fuer einen Pfad, der base_path bereits enthaelt."""
        parts = [p for p in full_path.split("/") if p]
        return "/".join([self.dav_root, *(quote(p) for p in parts)])

    def _full(self, rel: str) -> str:
        """Haengt base_path vor einen Report-relativen Pfad."""
        rel = normalize(rel)
        if self.base_path and rel:
            return f"{self.base_path}/{rel}"
        return self.base_path or rel

    def _abs(self, path: str) -> str:
        return self._url(self._full(path))

    def _request(self, method: str, url: str, **kw) -> requests.Response:
        try:
            return self.session.request(method, url, timeout=self.timeout, **kw)
        except requests.RequestException as exc:
            raise SinkError(f"Nextcloud nicht erreichbar ({method}): {exc}") from exc

    def _raise_for(self, resp: requests.Response, what: str) -> None:
        if resp.status_code == 401:
            raise SinkError("Nextcloud lehnt die Anmeldung ab (401). App-Passwort statt Login-Passwort verwenden.")
        if resp.status_code == 403:
            raise SinkError(f"Nextcloud verweigert den Zugriff (403) auf {what}.")
        if resp.status_code == 507:
            raise SinkError("Nextcloud meldet: kein Speicherplatz mehr (507).")
        if resp.status_code >= 400:
            raise SinkError(f"Nextcloud antwortet {resp.status_code} auf {what}")

    def _ensure_dir(self, rel_dir: str) -> None:
        """Legt rel_dir samt aller Zwischenebenen an -- base_path eingeschlossen.

        Nextcloud legt keine Elternverzeichnisse mit an: fehlt eine Ebene,
        antwortet MKCOL auf die naechste mit 409.
        """
        parts = [p for p in self._full(rel_dir).split("/") if p]
        walked = ""
        for part in parts:
            walked = f"{walked}/{part}" if walked else part
            if walked in self._known_dirs:
                continue
            resp = self._request("MKCOL", self._url(walked))
            if resp.status_code in (201, 405):  # angelegt bzw. existiert schon
                self._known_dirs.add(walked)
                continue
            self._raise_for(resp, f"Verzeichnis {walked}")
            self._known_dirs.add(walked)

    # -- API ----------------------------------------------------------------

    def check(self) -> None:
        """Verbindungstest: Basisverzeichnis muss erreichbar oder anlegbar sein."""
        resp = self._request("PROPFIND", self._abs(""), headers={"Depth": "0"})
        if resp.status_code == 404:
            self._ensure_dir("")
            return
        self._raise_for(resp, f"Basisverzeichnis /{self.base_path}")

    def put(self, remote_path: str, data: bytes) -> str:
        rel = normalize(remote_path)
        parent = "/".join(rel.split("/")[:-1])
        if parent:
            self._ensure_dir(parent)

        resp = self._request(
            "PUT",
            self._abs(rel),
            data=data,
            headers={"Content-Type": "application/octet-stream"},
        )
        self._raise_for(resp, f"Datei {rel}")
        log.debug("hochgeladen: %s (%d Bytes, HTTP %s)", rel, len(data), resp.status_code)
        return f"{self.url}/apps/files/?dir=/{self.base_path}/{parent}".rstrip("/")

    def describe(self) -> str:
        return f"Nextcloud {self.url} als {self.user} -> /{self.base_path}"

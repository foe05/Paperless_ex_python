import pytest

from paperless_export.sinks.base import SinkError, normalize
from paperless_export.sinks.local import LocalSink


class TestNormalize:
    @pytest.mark.parametrize("roh,erwartet", [
        ("/a/b/c", "a/b/c"),
        ("a//b/./c/", "a/b/c"),
        ("a", "a"),
        ("", ""),
    ])
    def test_pfade(self, roh, erwartet):
        assert normalize(roh) == erwartet

    def test_verzeichniswechsel_abgelehnt(self):
        with pytest.raises(SinkError, match=r"\.\."):
            normalize("a/../../etc/passwd")


class TestLocalSink:
    def test_legt_verzeichnisse_an(self, tmp_path):
        sink = LocalSink(tmp_path)
        pfad = sink.put("report/2025/datei.pdf", b"%PDF-1.4")
        assert (tmp_path / "report/2025/datei.pdf").read_bytes() == b"%PDF-1.4"
        assert pfad.endswith("datei.pdf")

    def test_ueberschreibt(self, tmp_path):
        sink = LocalSink(tmp_path)
        sink.put("a.txt", b"alt")
        sink.put("a.txt", b"neu")
        assert (tmp_path / "a.txt").read_bytes() == b"neu"

    def test_ausbruch_abgelehnt(self, tmp_path):
        with pytest.raises(SinkError):
            LocalSink(tmp_path).put("../ausserhalb.txt", b"x")


class FakeResponse:
    def __init__(self, status_code: int):
        self.status_code = status_code
        self.text = ""


class FakeSession:
    """Zeichnet WebDAV-Aufrufe auf, statt sie zu senden."""

    def __init__(self, antworten=None):
        self.auth = None
        self.verify = True
        self.headers = {}
        self.calls: list[tuple[str, str]] = []
        self.antworten = antworten or {}

    def request(self, method, url, **kw):
        self.calls.append((method, url))
        if (method, url) in self.antworten:
            return FakeResponse(self.antworten[(method, url)])
        return FakeResponse({"MKCOL": 201, "PUT": 201, "PROPFIND": 207}[method])


def make_sink(base_path="/Steuer", antworten=None):
    from paperless_export.sinks.nextcloud import NextcloudSink
    sink = NextcloudSink("https://cloud.example.org/", "foe", "app-pw", base_path)
    sink.session = FakeSession(antworten)
    return sink


class TestNextcloudSink:
    def test_basisverzeichnis_wird_mit_angelegt(self):
        # Nextcloud legt keine Elternverzeichnisse an -- /Steuer muss zuerst kommen
        sink = make_sink()
        sink.put("euer2025/bericht.pdf", b"x")
        mkcols = [u for m, u in sink.session.calls if m == "MKCOL"]
        assert mkcols == [
            "https://cloud.example.org/remote.php/dav/files/foe/Steuer",
            "https://cloud.example.org/remote.php/dav/files/foe/Steuer/euer2025",
        ]

    def test_datei_landet_unter_basispfad(self):
        sink = make_sink()
        sink.put("euer2025/bericht.pdf", b"x")
        puts = [u for m, u in sink.session.calls if m == "PUT"]
        assert puts == ["https://cloud.example.org/remote.php/dav/files/foe/Steuer/euer2025/bericht.pdf"]

    def test_verzeichnisse_nur_einmal_angelegt(self):
        sink = make_sink()
        sink.put("euer2025/a.pdf", b"x")
        sink.put("euer2025/b.xlsx", b"y")
        assert len([u for m, u in sink.session.calls if m == "MKCOL"]) == 2

    def test_vorhandenes_verzeichnis_ist_kein_fehler(self):
        url = "https://cloud.example.org/remote.php/dav/files/foe/Steuer"
        sink = make_sink(antworten={("MKCOL", url): 405})
        sink.put("euer2025/a.pdf", b"x")  # 405 = existiert bereits

    def test_ohne_basispfad(self):
        sink = make_sink(base_path="/")
        sink.put("euer2025/a.pdf", b"x")
        mkcols = [u for m, u in sink.session.calls if m == "MKCOL"]
        assert mkcols == ["https://cloud.example.org/remote.php/dav/files/foe/euer2025"]

    def test_check_legt_fehlendes_basisverzeichnis_an(self):
        url = "https://cloud.example.org/remote.php/dav/files/foe/Steuer"
        sink = make_sink(antworten={("PROPFIND", url): 404})
        sink.check()
        assert ("MKCOL", url) in sink.session.calls

    def test_sonderzeichen_werden_kodiert(self):
        sink = make_sink(base_path="/Steuer & Co")
        sink.put("Übersicht/a.pdf", b"x")
        assert "Steuer%20%26%20Co/%C3%9Cbersicht/a.pdf" in sink.session.calls[-1][1]

    def test_falsches_passwort(self):
        url = "https://cloud.example.org/remote.php/dav/files/foe/Steuer"
        sink = make_sink(antworten={("MKCOL", url): 401})
        with pytest.raises(SinkError, match="App-Passwort"):
            sink.put("a/b.pdf", b"x")

    def test_fehlende_zugangsdaten(self):
        from paperless_export.sinks.nextcloud import NextcloudSink
        with pytest.raises(SinkError, match="NEXTCLOUD_PASSWORD"):
            NextcloudSink("https://cloud.example.org", "foe", "", "/Steuer")

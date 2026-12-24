"""Offline-Test für n8n_export.py: python test_export.py (Exit 0 = gut). Kein Zugriff auf ein echtes n8n."""
import io
import json
import os
import tempfile
import threading
import urllib.error
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import n8n_export as ex

HIER = Path(__file__).resolve().parent
BEISPIEL = HIER / "examples" / "workflow.json"
KONFIG = HIER / "config.example.json"


def export(ziel, eingabe=BEISPIEL):
    with mock.patch.object(ex.OEFFNER, "open", side_effect=AssertionError("Netzzugriff im Test")):
        return ex.main(["--config", str(KONFIG), "--input", str(eingabe), "--out", str(ziel)])


def inhalt(ordner):
    return {p.relative_to(ordner).as_posix(): p.read_text(encoding="utf-8") for p in ordner.rglob("*") if p.is_file()}


def test_beispiel():
    """Der Export des Beispiels entspricht dem mitgelieferten Ergebnis."""
    with tempfile.TemporaryDirectory() as t:
        assert export(t) == 0
        assert not any(b"\r" in p.read_bytes() for p in Path(t).rglob("*") if p.is_file()), "Zeilenenden nicht LF"
        neu = inhalt(Path(t))
        assert neu == inhalt(HIER / "examples" / "output")
        for name, text in neu.items():
            assert "not-a-real-key" not in text, f"Beispielschlüssel steht noch in {name}"
            if name.endswith((".bpmn", ".svg")):
                ET.fromstring(text.encode("utf-8"))


def test_fremder_ordner_bleibt():
    with tempfile.TemporaryDirectory() as t:
        fremd = Path(t) / "n8n" / "wichtig.txt"
        fremd.parent.mkdir()
        fremd.write_text("bleibt", encoding="utf-8")
        assert export(t) == 2
        assert inhalt(Path(t)) == {"n8n/wichtig.txt": "bleibt"}


def test_zweiter_lauf():
    """Eigene alte Dateien verschwinden, fremde Dateien und zweck.md bleiben, auch nach einer Umbenennung."""
    with tempfile.TemporaryDirectory() as t:
        basis = Path(t) / "n8n"
        assert export(t) == 0
        alt = next(basis.rglob("technik.md")).parent
        (alt / "zweck.md").write_text("von Hand", encoding="utf-8")
        (basis / "notiz.txt").write_text("fremd", encoding="utf-8")
        wf = json.loads(BEISPIEL.read_text(encoding="utf-8"))
        wf["name"] = "Shop · Renamed"
        eingabe = Path(t) / "neu.json"
        eingabe.write_text(json.dumps(wf), encoding="utf-8")
        assert export(t, eingabe) == 0
        neu = next(basis.rglob("technik.md")).parent
        assert neu.name.endswith("__Renamed") and not alt.exists()
        assert (neu / "zweck.md").read_text(encoding="utf-8") == "von Hand"
        assert (basis / "notiz.txt").read_text(encoding="utf-8") == "fremd"
        # Workflow in n8n gelöscht: Erzeugtes geht, die Handnotiz bleibt
        wf["id"] = "DEMO000000000002"
        eingabe.write_text(json.dumps(wf), encoding="utf-8")
        assert export(t, eingabe) == 0
        assert [p.name for p in neu.iterdir()] == ["zweck.md"]
        # leere Antwort löscht nichts
        vorher = inhalt(basis)
        eingabe.write_text("[]", encoding="utf-8")
        assert export(t, eingabe) == 2 and inhalt(basis) == vorher


def test_fremde_datei_im_weg():
    with tempfile.TemporaryDirectory() as t:
        basis = Path(t) / "n8n"
        basis.mkdir()
        ex.marker_schreiben(basis, [])
        (basis / "katalog.json").write_text("fremd", encoding="utf-8")
        vorher = inhalt(basis)
        assert export(t) == 2 and inhalt(basis) == vorher


def test_link_nach_aussen():
    """Ein Bereichsordner, der als Link aus dem Zielordner führt, wird nicht beschrieben."""
    with tempfile.TemporaryDirectory() as t:
        draussen, basis = Path(t) / "draussen", Path(t) / "n8n"
        draussen.mkdir()
        basis.mkdir()
        ex.marker_schreiben(basis, [])
        if os.name == "nt":   # Junction, Symlinks brauchen unter Windows Sonderrechte
            import _winapi
            _winapi.CreateJunction(str(draussen), str(basis / "Shop"))
        else:
            (basis / "Shop").symlink_to(draussen, target_is_directory=True)
        vorher = (basis / ex.MARKER).read_bytes()
        assert export(t) == 2 and not any(draussen.iterdir())
        assert (basis / ex.MARKER).read_bytes() == vorher


def test_manipulierter_marker():
    with tempfile.TemporaryDirectory() as t:
        draussen = Path(t) / "draussen.txt"
        draussen.write_text("bleibt", encoding="utf-8")
        basis = Path(t) / "n8n"
        basis.mkdir()
        for eintrag in ("../draussen.txt", str(draussen), "."):
            ex.marker_schreiben(basis, [eintrag])
            assert export(t) == 2 and draussen.exists(), eintrag
        (basis / ex.MARKER).write_text("kaputt", encoding="utf-8")
        assert export(t) == 2 and draussen.exists()


def test_ausschluss():
    wf = {"id": "a", "name": "Private stuff"}
    assert ex.ist_ausgeklammert(wf, dict(ex.STANDARD, exclude_ids=["a"]))
    assert ex.ist_ausgeklammert(wf, dict(ex.STANDARD, exclude_name_contains=["private"]))
    assert not ex.ist_ausgeklammert(wf, ex.STANDARD)


def test_api():
    """Seitenweiser Abruf mit nachgestellten Antworten, Schlüssel nur aus der Umgebung."""
    cfg = dict(ex.STANDARD, api_url="https://n8n.example.com/api/v1/")
    seiten = [{"data": [{"id": "1"}], "nextCursor": "c2"}, {"data": [{"id": "2"}], "nextCursor": None}]
    antworten = [io.BytesIO(json.dumps(s).encode()) for s in seiten]
    with mock.patch.dict(os.environ, {"N8N_API_KEY": "demo"}), \
            mock.patch.object(ex.OEFFNER, "open", side_effect=antworten) as auf:
        assert [w["id"] for w in ex.alle_workflows(cfg)] == ["1", "2"]
    anfragen = [a.args[0] for a in auf.call_args_list]
    assert all(r.get_method() == "GET" and r.get_header("X-n8n-api-key") == "demo" for r in anfragen)
    assert anfragen[1].full_url == "https://n8n.example.com/api/v1/workflows?limit=250&cursor=c2"
    with mock.patch.dict(os.environ):
        os.environ.pop("N8N_API_KEY", None)
        try:
            ex.alle_workflows(cfg)
        except ex.Abbruch:
            pass
        else:
            raise AssertionError("fehlender Schlüssel nicht gemeldet")


def link(ziel, ort):
    if os.name == "nt":   # Junction, Symlinks brauchen unter Windows Sonderrechte
        import _winapi
        _winapi.CreateJunction(str(ziel), str(ort))
    else:
        ort.symlink_to(ziel, target_is_directory=True)


def test_fremde_notiz_hinter_link():
    """Eine zweck.md hinter einem Link nach außen wird nicht herausgezogen."""
    with tempfile.TemporaryDirectory() as t:
        draussen, basis = Path(t) / "draussen", Path(t) / "n8n"
        notiz = draussen / "DEMO000000000001__alt" / "zweck.md"
        notiz.parent.mkdir(parents=True)
        notiz.write_text("fremd", encoding="utf-8")
        basis.mkdir()
        ex.marker_schreiben(basis, [])
        link(draussen, basis / "Sonstwo")
        export(t)
        assert notiz.read_text(encoding="utf-8") == "fremd"
        assert not list((basis / "Shop").rglob("zweck.md"))


def test_umleitung():
    """Der API-Schlüssel geht bei einer Umleitung nicht an einen anderen Server."""
    gesehen = []

    class Ziel(BaseHTTPRequestHandler):
        def do_GET(self):
            gesehen.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    ziel = HTTPServer(("127.0.0.1", 0), Ziel)

    class Quelle(Ziel):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{ziel.server_port}/")
            self.end_headers()

    quelle = HTTPServer(("127.0.0.1", 0), Quelle)
    for s in (ziel, quelle):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        cfg = dict(ex.STANDARD, api_url=f"http://127.0.0.1:{quelle.server_port}/api/v1")
        with mock.patch.dict(os.environ, {"N8N_API_KEY": "demo", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}):
            try:
                ex.alle_workflows(cfg)
            except urllib.error.HTTPError as e:
                assert e.code == 302
            else:
                raise AssertionError("Umleitung wurde befolgt")
        assert not gesehen
    finally:
        for s in (ziel, quelle):
            s.shutdown()
            s.server_close()


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f()
    print("ok")

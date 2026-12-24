"""Kleiner Test für bpmn.py: python test_bpmn.py  (Exit 0 = gut)."""
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from bpmn import bauen, pruefen

NS = {"bpmn": "http://www.omg.org/spec/BPMN/20100524/MODEL",
      "bpmndi": "http://www.omg.org/spec/BPMN/20100524/DI"}

SPEZ = {
    "id": "test_bestellung", "name": "Testbestellung", "pool": "Beispiel & Co",
    "lanes": [{"id": "k", "name": "Kunde"}, {"id": "s", "name": "System"}],
    "nodes": [
        {"id": "s1", "type": "start_message", "name": "Formular abgeschickt", "lane": "k"},
        {"id": "t1", "type": "service", "name": "Zahlung prüfen", "lane": "s"},
        {"id": "g1", "type": "xor", "name": "bezahlt?", "lane": "s"},
        {"id": "t2", "type": "script", "name": "PDF erzeugen", "lane": "s"},
        {"id": "w1", "type": "event_timer", "name": "3 min warten", "lane": "s", "timer": "R/PT3M"},
        {"id": "t3", "type": "send", "name": "Mail an Kunde", "lane": "s"},
        {"id": "e1", "type": "end", "name": "zugestellt", "lane": "k"},
    ],
    "flows": [
        {"from": "s1", "to": "t1"}, {"from": "t1", "to": "g1"},
        {"from": "g1", "to": "t2", "name": "ja"}, {"from": "g1", "to": "w1", "name": "nein"},
        {"from": "w1", "to": "t1"}, {"from": "t2", "to": "t3"}, {"from": "t3", "to": "e1"},
    ],
}


def test():
    assert pruefen(SPEZ) == [], pruefen(SPEZ)
    x, s = bauen(SPEZ)
    baum = ET.fromstring(x.encode("utf-8"))
    ids = {e.get("id") for e in baum.iter() if e.get("id")}
    refs = [e.get("bpmnElement") for e in baum.iter() if e.get("bpmnElement")]
    assert all(r in ids for r in refs), "DI zeigt auf fehlende Elemente"
    proc = baum.find("bpmn:process", NS)
    assert len(proc.findall("bpmn:sequenceFlow", NS)) == 7
    assert proc.find("bpmn:startEvent/bpmn:messageEventDefinition", NS) is not None
    assert len(baum.findall(".//bpmndi:BPMNEdge", NS)) == 7
    ET.fromstring(s.encode("utf-8"))  # SVG ist gültiges XML
    # gekürzte Namen dürfen kein Sonderzeichen zerschneiden
    _, s = bauen(dict(SPEZ, pool="x" * 78 + "&&&&"))
    ET.fromstring(s.encode("utf-8"))
    kaputt = dict(SPEZ, flows=SPEZ["flows"][:-1])
    assert any("keinen Ausgang" in f for f in pruefen(kaputt))
    ohne_typ = dict(SPEZ, nodes=SPEZ["nodes"] + [{"id": "neu", "lane": "s"}])
    assert any("unbekannter Typ" in f for f in pruefen(ohne_typ))
    # fehlende Eingabedatei: FEHLER-Zeile statt Traceback
    r = subprocess.run([sys.executable, str(Path(__file__).with_name("bpmn.py")), "gibt-es-nicht.json"],
                       capture_output=True, text=True)
    assert r.returncode == 1 and r.stdout.startswith("FEHLER") and not r.stderr, r


if __name__ == "__main__":
    test()
    print("ok")

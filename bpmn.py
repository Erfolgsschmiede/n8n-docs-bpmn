"""BPMN-Generator: Prozessbeschreibung (JSON) rein, BPMN 2.0 und SVG raus.

Eingabe: eine Prozess-Spezifikation als dict (JSON), Format siehe SPECIFICATION.md.
Ausgabe: BPMN 2.0 XML (mit Diagramm-Koordinaten, öffnet in Camunda Modeler / bpmn.io)
und ein SVG zum Ansehen. Nur Standardbibliothek.

    python bpmn.py spez.json            -> spez.bpmn + spez.svg daneben
"""
import json
import sys
from html import escape
from pathlib import Path

TYPEN_EVENT = {"start", "start_timer", "start_message", "start_signal", "start_error",
               "end", "end_error", "end_message", "end_terminate",
               "event_timer", "event_message", "event_signal", "event_send"}
TYPEN_GATEWAY = {"xor", "and", "or", "event_gw"}
TYPEN_TASK = {"task", "user", "service", "script", "send", "receive", "manual", "call", "rule", "sub"}
ALLE_TYPEN = TYPEN_EVENT | TYPEN_GATEWAY | TYPEN_TASK

TASK_W, TASK_H = 150, 70
EV, GW = 36, 50
SPALTE = 200          # Abstand der Spalten
ZEILE = 100           # Höhe einer Zeile in einer Bahn
BAHN_KOPF = 30        # Breite des Bahnnamens links
POOL_KOPF = 30
RAND = 20


# ---------------------------------------------------------------- Prüfung

def pruefen(spez):
    """Gibt eine Liste von Fehlern zurück (leer = gut)."""
    f = []
    for k in ("id", "name", "nodes", "flows"):
        if k not in spez:
            f.append(f"Feld fehlt: {k}")
    if f:
        return f
    ids = set()
    bahnen = {b["id"] for b in spez.get("lanes", [])}
    for n in spez["nodes"]:
        if n.get("id") in ids:
            f.append(f"doppelte id {n.get('id')}")
        ids.add(n.get("id"))
        if n.get("type") not in ALLE_TYPEN:
            f.append(f"unbekannter Typ {n.get('type')} bei {n.get('id')}")
        if bahnen and n.get("lane") not in bahnen:
            f.append(f"Knoten {n.get('id')} hat keine gültige lane ({n.get('lane')})")
    for fl in spez["flows"]:
        if fl.get("from") not in ids or fl.get("to") not in ids:
            f.append(f"Fluss {fl.get('from')} -> {fl.get('to')} zeigt ins Leere")
    if f:
        return f
    starts = [n for n in spez["nodes"] if n["type"].startswith("start")]
    if not starts:
        f.append("kein Startereignis")
    ein = {n["id"]: 0 for n in spez["nodes"]}
    aus = {n["id"]: 0 for n in spez["nodes"]}
    for fl in spez["flows"]:
        if fl.get("from") in aus:
            aus[fl["from"]] += 1
        if fl.get("to") in ein:
            ein[fl["to"]] += 1
    for n in spez["nodes"]:
        t = n["type"]
        if t.startswith("start") and ein[n["id"]]:
            f.append(f"Start {n['id']} hat eingehende Flüsse")
        if t.startswith("end") and aus[n["id"]]:
            f.append(f"Ende {n['id']} hat ausgehende Flüsse")
        if not t.startswith("start") and not ein[n["id"]]:
            f.append(f"Knoten {n['id']} wird nie erreicht")
        if not t.startswith("end") and not aus[n["id"]]:
            f.append(f"Knoten {n['id']} hat keinen Ausgang (Ende fehlt)")
    return f


# ---------------------------------------------------------------- Layout

def _groesse(t):
    if t in TYPEN_EVENT:
        return EV, EV
    if t in TYPEN_GATEWAY:
        return GW, GW
    return TASK_W, TASK_H


def layout(spez):
    knoten = {n["id"]: dict(n) for n in spez["nodes"]}
    reihenfolge = [n["id"] for n in spez["nodes"]]
    aus = {k: [] for k in knoten}
    for fl in spez["flows"]:
        aus[fl["from"]].append(fl["to"])

    # Rückkanten per Tiefensuche finden (Schleifen)
    rueck, zustand = set(), {}

    def dfs(start):
        stapel = [(start, iter(aus[start]))]
        zustand[start] = 1
        while stapel:
            v, it = stapel[-1]
            w = next(it, None)
            if w is None:
                zustand[v] = 2
                stapel.pop()
                continue
            if zustand.get(w) == 1:
                rueck.add((v, w))
            elif w not in zustand:
                zustand[w] = 1
                stapel.append((w, iter(aus[w])))

    for k in reihenfolge:
        if knoten[k]["type"].startswith("start") and k not in zustand:
            dfs(k)
    for k in reihenfolge:
        if k not in zustand:
            dfs(k)

    # Spalte = längster Weg ohne Rückkanten (Kahn)
    ein = {k: 0 for k in knoten}
    for v in knoten:
        for w in aus[v]:
            if (v, w) not in rueck:
                ein[w] += 1
    spalte = {k: 0 for k in knoten}
    offen = [k for k in reihenfolge if ein[k] == 0]
    while offen:
        v = offen.pop(0)
        for w in aus[v]:
            if (v, w) in rueck:
                continue
            spalte[w] = max(spalte[w], spalte[v] + 1)
            ein[w] -= 1
            if ein[w] == 0:
                offen.append(w)

    bahnen = spez.get("lanes") or [{"id": "_", "name": ""}]
    if not spez.get("lanes"):
        for k in knoten:
            knoten[k]["lane"] = "_"
    # Zeile je Bahn und Spalte vergeben
    belegt = {}
    zeilen_je_bahn = {b["id"]: 1 for b in bahnen}
    for k in reihenfolge:
        b, s = knoten[k]["lane"], spalte[k]
        z = belegt.get((b, s), 0)
        belegt[(b, s)] = z + 1
        knoten[k]["_zeile"] = z
        zeilen_je_bahn[b] = max(zeilen_je_bahn[b], z + 1)

    hat_bahnen = bool(spez.get("lanes"))
    x0 = RAND + (POOL_KOPF + BAHN_KOPF if hat_bahnen else 0)
    y = RAND
    bahn_box = {}
    for b in bahnen:
        h = zeilen_je_bahn[b["id"]] * ZEILE + 20
        bahn_box[b["id"]] = (y, h)
        y += h
    max_spalte = max(spalte.values()) if spalte else 0
    breite = x0 + (max_spalte + 1) * SPALTE + RAND
    for k, n in knoten.items():
        w, h = _groesse(n["type"])
        by, _ = bahn_box[n["lane"]]
        mx = x0 + 30 + spalte[k] * SPALTE + TASK_W / 2
        my = by + 10 + n["_zeile"] * ZEILE + ZEILE / 2
        n["_box"] = (mx - w / 2, my - h / 2, w, h)
    return knoten, rueck, bahnen, bahn_box, (breite, y + RAND), hat_bahnen


def _wege(spez, knoten, rueck, hoehe):
    wege = []
    unten = hoehe - RAND - 8
    for i, fl in enumerate(spez["flows"]):
        a, b = knoten[fl["from"]]["_box"], knoten[fl["to"]]["_box"]
        ax, ay = a[0] + a[2], a[1] + a[3] / 2
        bx, by = b[0], b[1] + b[3] / 2
        if (fl["from"], fl["to"]) in rueck or bx <= ax:
            # Schleife: unten herum
            ax2, ay2 = a[0] + a[2] / 2, a[1] + a[3]
            bx2, by2 = b[0] + b[2] / 2, b[1] + b[3]
            tief = unten - (i % 4) * 6
            pkte = [(ax2, ay2), (ax2, tief), (bx2, tief), (bx2, by2)]
        elif abs(ay - by) < 1:
            pkte = [(ax, ay), (bx, by)]
        elif knoten[fl["from"]]["type"] in TYPEN_GATEWAY:
            # Verzweigung: senkrecht aus der oberen/unteren Spitze, dann waagerecht
            cx = a[0] + a[2] / 2
            sy = a[1] + a[3] if by > ay else a[1]
            pkte = [(cx, sy), (cx, by), (bx, by)]
        else:
            mx = ax + 20
            pkte = [(ax, ay), (mx, ay), (mx, by), (bx, by)]
        wege.append(pkte)
    return wege


# ---------------------------------------------------------------- BPMN XML

XML_TAG = {
    "start": "startEvent", "start_timer": "startEvent", "start_message": "startEvent",
    "start_signal": "startEvent", "start_error": "startEvent",
    "end": "endEvent", "end_error": "endEvent", "end_message": "endEvent", "end_terminate": "endEvent",
    "event_timer": "intermediateCatchEvent", "event_message": "intermediateCatchEvent",
    "event_signal": "intermediateCatchEvent", "event_send": "intermediateThrowEvent",
    "xor": "exclusiveGateway", "and": "parallelGateway", "or": "inclusiveGateway", "event_gw": "eventBasedGateway",
    "task": "task", "user": "userTask", "service": "serviceTask", "script": "scriptTask",
    "send": "sendTask", "receive": "receiveTask", "manual": "manualTask", "call": "callActivity",
    "rule": "businessRuleTask", "sub": "subProcess",
}
DEF = {"start_timer": "timerEventDefinition", "event_timer": "timerEventDefinition",
       "start_message": "messageEventDefinition", "event_message": "messageEventDefinition",
       "end_message": "messageEventDefinition", "event_send": "messageEventDefinition",
       "start_signal": "signalEventDefinition", "event_signal": "signalEventDefinition",
       "start_error": "errorEventDefinition", "end_error": "errorEventDefinition",
       "end_terminate": "terminateEventDefinition"}


def _xid(s):
    s = "".join(c if c.isalnum() or c in "_-." else "_" for c in str(s))
    return s if s[:1].isalpha() or s[:1] == "_" else "n_" + s


def xml(spez, knoten, rueck, bahnen, bahn_box, groesse, hat_bahnen):
    pid = "P_" + _xid(spez["id"])
    a = lambda s: escape(str(s), quote=True)
    z = ['<?xml version="1.0" encoding="UTF-8"?>',
         '<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL" '
         'xmlns:bpmndi="http://www.omg.org/spec/BPMN/20100524/DI" '
         'xmlns:dc="http://www.omg.org/spec/DD/20100524/DC" '
         'xmlns:di="http://www.omg.org/spec/DD/20100524/DI" '
         f'id="Defs_{_xid(spez["id"])}" targetNamespace="urn:n8n-docs-bpmn" '
         'exporter="n8n-docs-bpmn" exporterVersion="1.0">']
    if hat_bahnen:
        z.append(f'  <bpmn:collaboration id="C_{_xid(spez["id"])}">')
        z.append(f'    <bpmn:participant id="Pool_{_xid(spez["id"])}" name="{a(spez.get("pool", spez["name"]))}" processRef="{pid}" />')
        z.append('  </bpmn:collaboration>')
    z.append(f'  <bpmn:process id="{pid}" name="{a(spez["name"])}" isExecutable="false">')
    if spez.get("doc"):
        z.append(f'    <bpmn:documentation>{a(spez["doc"])}</bpmn:documentation>')
    if hat_bahnen:
        z.append('    <bpmn:laneSet id="LS_1">')
        for b in bahnen:
            z.append(f'      <bpmn:lane id="L_{_xid(b["id"])}" name="{a(b["name"])}">')
            for k, n in knoten.items():
                if n["lane"] == b["id"]:
                    z.append(f'        <bpmn:flowNodeRef>N_{_xid(k)}</bpmn:flowNodeRef>')
            z.append('      </bpmn:lane>')
        z.append('    </bpmn:laneSet>')
    fid = lambda i: f"F_{i}"
    ein = {k: [] for k in knoten}
    aus = {k: [] for k in knoten}
    for i, fl in enumerate(spez["flows"]):
        aus[fl["from"]].append(fid(i))
        ein[fl["to"]].append(fid(i))
    for k, n in knoten.items():
        tag = XML_TAG[n["type"]]
        extra = ""
        if n["type"] == "call" and n.get("ref"):
            extra = f' calledElement="{a(n["ref"])}"'
        z.append(f'    <bpmn:{tag} id="N_{_xid(k)}" name="{a(n.get("name", ""))}"{extra}>')
        if n.get("doc"):
            z.append(f'      <bpmn:documentation>{a(n["doc"])}</bpmn:documentation>')
        for i in ein[k]:
            z.append(f'      <bpmn:incoming>{i}</bpmn:incoming>')
        for o in aus[k]:
            z.append(f'      <bpmn:outgoing>{o}</bpmn:outgoing>')
        if n["type"] in DEF:
            d = DEF[n["type"]]
            if d == "timerEventDefinition" and n.get("timer"):
                z.append(f'      <bpmn:{d} id="D_{_xid(k)}"><bpmn:timeCycle>{a(n["timer"])}</bpmn:timeCycle></bpmn:{d}>')
            else:
                z.append(f'      <bpmn:{d} id="D_{_xid(k)}" />')
        z.append(f'    </bpmn:{tag}>')
    for i, fl in enumerate(spez["flows"]):
        name = f' name="{a(fl["name"])}"' if fl.get("name") else ""
        z.append(f'    <bpmn:sequenceFlow id="{fid(i)}"{name} sourceRef="N_{_xid(fl["from"])}" targetRef="N_{_xid(fl["to"])}" />')
    z.append('  </bpmn:process>')

    # Diagramm
    plane = f"C_{_xid(spez['id'])}" if hat_bahnen else pid
    z.append('  <bpmndi:BPMNDiagram id="Diagramm_1">')
    z.append(f'    <bpmndi:BPMNPlane id="Ebene_1" bpmnElement="{plane}">')
    breite, hoehe = groesse
    if hat_bahnen:
        y0 = bahn_box[bahnen[0]["id"]][0]
        ges_h = sum(h for _, h in bahn_box.values())
        z.append(f'      <bpmndi:BPMNShape id="Pool_{_xid(spez["id"])}_di" bpmnElement="Pool_{_xid(spez["id"])}" isHorizontal="true">'
                 f'<dc:Bounds x="{RAND}" y="{y0}" width="{breite - 2 * RAND}" height="{ges_h}" /></bpmndi:BPMNShape>')
        for b in bahnen:
            by, bh = bahn_box[b["id"]]
            z.append(f'      <bpmndi:BPMNShape id="L_{_xid(b["id"])}_di" bpmnElement="L_{_xid(b["id"])}" isHorizontal="true">'
                     f'<dc:Bounds x="{RAND + POOL_KOPF}" y="{by}" width="{breite - 2 * RAND - POOL_KOPF}" height="{bh}" /></bpmndi:BPMNShape>')
    for k, n in knoten.items():
        x, y, w, h = n["_box"]
        mark = ' isMarkerVisible="true"' if n["type"] == "xor" else ""
        z.append(f'      <bpmndi:BPMNShape id="N_{_xid(k)}_di" bpmnElement="N_{_xid(k)}"{mark}>'
                 f'<dc:Bounds x="{x:.0f}" y="{y:.0f}" width="{w}" height="{h}" /></bpmndi:BPMNShape>')
    for i, pkte in enumerate(_wege(spez, knoten, rueck, hoehe)):
        z.append(f'      <bpmndi:BPMNEdge id="{fid(i)}_di" bpmnElement="{fid(i)}">')
        for px, py in pkte:
            z.append(f'        <di:waypoint x="{px:.0f}" y="{py:.0f}" />')
        z.append('      </bpmndi:BPMNEdge>')
    z.append('    </bpmndi:BPMNPlane>')
    z.append('  </bpmndi:BPMNDiagram>')
    z.append('</bpmn:definitions>')
    return "\n".join(z) + "\n"


# ---------------------------------------------------------------- SVG

TASK_ZEICHEN = {"user": "Mensch", "service": "System", "script": "Skript", "send": "sendet",
                "receive": "empfängt", "manual": "Hand", "call": "Unterablauf", "rule": "Regel", "sub": "Teilprozess"}
BAHN_FARBE = ["#f7f4ec", "#eef2f7", "#f3f0f7", "#eef6f1", "#f8efef", "#f2f2f2"]


def _umbruch(text, zeichen):
    woerter, zeilen, z = str(text).split(), [], ""
    for w in woerter:
        while len(w) > zeichen:
            if z:
                zeilen.append(z)
                z = ""
            zeilen.append(w[:zeichen - 1] + "-")
            w = w[zeichen - 1:]
        if len(z) + len(w) + (1 if z else 0) <= zeichen:
            z = (z + " " + w).strip()
        else:
            zeilen.append(z)
            z = w
    if z:
        zeilen.append(z)
    return zeilen


def _text(x, y, text, zeichen=22, max_zeilen=4, groesse=11, anker="middle", farbe="#1b2a41", fett=False):
    zl = _umbruch(text, zeichen)
    if len(zl) > max_zeilen:
        zl = zl[:max_zeilen]
        zl[-1] = zl[-1][:zeichen - 1] + "…"
    y0 = y - (len(zl) - 1) * (groesse + 2) / 2
    gew = ' font-weight="600"' if fett else ""
    return "".join(f'<text x="{x:.0f}" y="{y0 + i * (groesse + 2) + groesse / 3:.0f}" font-size="{groesse}" '
                   f'text-anchor="{anker}" fill="{farbe}"{gew}>{escape(t)}</text>' for i, t in enumerate(zl))


def svg(spez, knoten, rueck, bahnen, bahn_box, groesse, hat_bahnen):
    breite, hoehe = groesse
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{breite:.0f}" height="{hoehe + 30:.0f}" '
         f'viewBox="0 0 {breite:.0f} {hoehe + 30:.0f}" font-family="Segoe UI, Arial, Helvetica, sans-serif">',
         '<defs><marker id="pfeil" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="8" markerHeight="8" orient="auto">'
         '<path d="M0,0 L10,5 L0,10 z" fill="#1b2a41"/></marker></defs>',
         f'<rect width="100%" height="100%" fill="#ffffff"/>']
    if hat_bahnen:
        y0 = bahn_box[bahnen[0]["id"]][0]
        ges_h = sum(h for _, h in bahn_box.values())
        o.append(f'<rect x="{RAND}" y="{y0}" width="{breite - 2 * RAND}" height="{ges_h}" fill="none" stroke="#1b2a41" stroke-width="1.5"/>')
        o.append(f'<text transform="translate({RAND + 19},{y0 + ges_h / 2}) rotate(-90)" font-size="13" font-weight="700" '
                 f'text-anchor="middle" fill="#1b2a41">{escape(str(spez.get("pool", spez["name"]))[:80])}</text>')
        for i, b in enumerate(bahnen):
            by, bh = bahn_box[b["id"]]
            o.append(f'<rect x="{RAND + POOL_KOPF}" y="{by}" width="{breite - 2 * RAND - POOL_KOPF}" height="{bh}" '
                     f'fill="{BAHN_FARBE[i % len(BAHN_FARBE)]}" stroke="#1b2a41" stroke-width="0.8"/>')
            o.append(f'<line x1="{RAND + POOL_KOPF + BAHN_KOPF}" y1="{by}" x2="{RAND + POOL_KOPF + BAHN_KOPF}" y2="{by + bh}" stroke="#1b2a41" stroke-width="0.8"/>')
            o.append(f'<text transform="translate({RAND + POOL_KOPF + 19},{by + bh / 2}) rotate(-90)" font-size="11" '
                     f'text-anchor="middle" fill="#1b2a41">{escape(str(b["name"])[:40])}</text>')
    for fl, pkte in zip(spez["flows"], _wege(spez, knoten, rueck, hoehe)):
        d = "M" + " L".join(f"{x:.0f},{y:.0f}" for x, y in pkte)
        o.append(f'<path d="{d}" fill="none" stroke="#1b2a41" stroke-width="1.2" marker-end="url(#pfeil)"/>')
        if fl.get("name"):
            # gerade Linie: mittig darüber; mit Knick: am Beginn des letzten Abschnitts,
            # so trennen sich Beschriftungen von Linien, die am selben Punkt starten
            (x1, y1), (x2, y2) = pkte[0], pkte[1]
            if len(pkte) == 2 and abs(y1 - y2) < 1:
                o.append(_text((x1 + x2) / 2, y1 - 8, fl["name"], 18, 2, 10, "middle", "#7a4b00"))
            elif len(pkte) == 2:
                o.append(_text(x1 + 5, (y1 + y2) / 2, fl["name"], 18, 2, 10, "start", "#7a4b00"))
            else:
                bx, by = pkte[-2]
                ex, ey = pkte[-1]
                if abs(by - ey) < 1:   # letzter Abschnitt waagerecht
                    o.append(_text(bx + 6, by - 8, fl["name"], 18, 2, 10, "start", "#7a4b00"))
                else:                  # letzter Abschnitt senkrecht (Schleife unten herum)
                    o.append(_text(bx + 5, (by + ey) / 2, fl["name"], 18, 2, 10, "start", "#7a4b00"))
    for k, n in knoten.items():
        x, y, w, h = n["_box"]
        cx, cy, t = x + w / 2, y + h / 2, n["type"]
        name = n.get("name", "")
        if t in TYPEN_EVENT:
            r = w / 2
            if t.startswith("start"):
                o.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#eef6f1" stroke="#2e7d32" stroke-width="1.5"/>')
            elif t.startswith("end"):
                o.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#f8efef" stroke="#8e1b1b" stroke-width="3.5"/>')
            else:
                o.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#fff" stroke="#1b2a41" stroke-width="1.2"/>'
                         f'<circle cx="{cx}" cy="{cy}" r="{r - 4}" fill="none" stroke="#1b2a41" stroke-width="1.2"/>')
            sym = {"timer": "⏱", "message": "✉", "signal": "△", "error": "ϟ", "send": "✉", "terminate": "●"}
            for key, s in sym.items():
                if t.endswith(key):
                    o.append(f'<text x="{cx}" y="{cy + 5}" font-size="14" text-anchor="middle" fill="#1b2a41">{s}</text>')
            o.append(_text(cx, y + h + 14, name, 22, 3, 10))
        elif t in TYPEN_GATEWAY:
            o.append(f'<path d="M{cx},{y} L{x + w},{cy} L{cx},{y + h} L{x},{cy} z" fill="#fff8e6" stroke="#b8860b" stroke-width="1.5"/>')
            s = {"xor": "✕", "and": "+", "or": "○", "event_gw": "⬠"}[t]
            o.append(f'<text x="{cx}" y="{cy + 6}" font-size="18" text-anchor="middle" fill="#7a4b00">{s}</text>')
            o.append(_text(cx, y - 14, name, 26, 2, 10))
        else:
            dick = 3 if t == "call" else 1.3
            o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="#ffffff" stroke="#1b2a41" stroke-width="{dick}"/>')
            if t in TASK_ZEICHEN:
                o.append(f'<text x="{x + 6}" y="{y + 12}" font-size="8.5" fill="#8a7a55">{TASK_ZEICHEN[t]}</text>')
            o.append(_text(cx, cy + 3, name, 23, 4, 11))
    o.append(_text(RAND, hoehe + 12, f"{spez['name']}  ·  BPMN 2.0  ·  Quelle: {spez['id']}.json", 200, 1, 10, "start", "#6b7280"))
    o.append("</svg>")
    return "\n".join(o) + "\n"


def bauen(spez):
    """Gibt (bpmn_xml, svg_text) zurück. Wirft ValueError bei ungültiger Spezifikation."""
    f = pruefen(spez)
    if f:
        raise ValueError("; ".join(f))
    teile = layout(spez)
    return xml(spez, *teile), svg(spez, *teile)


def datei_bauen(pfad):
    p = Path(pfad)
    spez = json.loads(p.read_text(encoding="utf-8-sig"))
    x, s = bauen(spez)
    p.with_suffix(".bpmn").write_text(x, encoding="utf-8", newline="\n")
    p.with_suffix(".svg").write_text(s, encoding="utf-8", newline="\n")
    return p.with_suffix(".bpmn"), p.with_suffix(".svg")


if __name__ == "__main__":
    fehler = 0
    for arg in sys.argv[1:]:
        try:
            print(*datei_bauen(arg))
        except (OSError, ValueError) as e:
            fehler += 1
            print(f"FEHLER {arg}: {e}")
    sys.exit(1 if fehler else 0)

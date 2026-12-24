"""Dokumentation aller Workflows einer n8n-Instanz erzeugen (nur lesend, nur GET).

Holt alle Workflows über die REST-API, ersetzt erkannte Zugangsdaten und schreibt je Workflow:
  n8n/<Bereich>/<id>__<name>/workflow.json   bereinigter Export (Zugänge nur als Name/ID)
                             ablauf.json      BPMN-Spezifikation (automatisch aus den Verbindungen)
                             ablauf.bpmn/.svg Diagramm
                             technik.md       Steckbrief, Auslöser, Knoten mit Kernparametern und vollem Code
und n8n/katalog.json. Ausgeschlossene Workflows stehen nur mit Name und ID im Katalog.

    N8N_API_KEY=... python n8n_export.py --config config.json --out docs
    python n8n_export.py --input examples/workflow.json --out docs      (offline)
"""
import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

from bpmn import bauen
from geheim import filtern, filtern_tief

TOOL = "n8n-docs-bpmn"
MARKER = ".n8n-docs-bpmn.json"   # liegt im Ausgabeordner und nennt alle selbst erzeugten Dateien
STANDARD = {
    "api_url": "",               # z. B. https://n8n.example.com/api/v1
    "editor_url": "",            # leer = kein Editor-Link
    "n8n_lane": "n8n",
    "hosts": {},                 # Rechnername oder IP aus HTTP-Knoten -> Bahnname
    "ssh_lanes": {},             # Textteil im Namen des SSH-Zugangs -> Bahnname
    "area_separator": " · ",     # "Bereich · Name"
    "default_area": "Sonstige",
    "exclude_ids": [],
    "exclude_name_contains": [],
}


class Abbruch(Exception):
    """Fehler mit verständlicher Meldung, es wurde nichts gelöscht."""


class KeineUmleitung(urllib.request.HTTPRedirectHandler):
    """Umleitungen ablehnen: urllib würde den API-Schlüssel sonst an den neuen Server mitschicken."""

    def redirect_request(self, *args, **kwargs):
        return None   # endet als HTTPError mit dem Statuscode der Umleitung


OEFFNER = urllib.request.build_opener(KeineUmleitung)


def alle_workflows(cfg):
    api, key = cfg["api_url"].rstrip("/"), os.environ.get("N8N_API_KEY", "")
    if not api:
        raise Abbruch("api_url fehlt in der Konfiguration")
    if not key:
        raise Abbruch("Umgebungsvariable N8N_API_KEY ist nicht gesetzt")
    daten, cursor = [], None
    while True:
        q = {"limit": 250}
        if cursor:
            q["cursor"] = cursor
        req = urllib.request.Request(f"{api}/workflows?{urllib.parse.urlencode(q)}",
                                     headers={"X-N8N-API-KEY": key, "Accept": "application/json"})
        with OEFFNER.open(req, timeout=60) as r:
            a = json.loads(r.read().decode("utf-8"))
        daten += a.get("data", [])
        cursor = a.get("nextCursor")
        if not cursor:
            return daten


# ---------------------------------------------------------------- Einordnung

def kurz(t):
    return t.split(".")[-1] if t else ""


def ist_ausgeklammert(wf, cfg):
    name = wf.get("name", "").lower()
    return wf["id"] in cfg["exclude_ids"] or any(t.lower() in name for t in cfg["exclude_name_contains"])


def bereich(name, cfg):
    trenner = cfg["area_separator"]
    return name.split(trenner)[0].strip() if trenner and trenner in name else cfg["default_area"]


def slug(s, n=60):
    s = s.replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss").replace("Ä", "Ae").replace("Ö", "Oe").replace("Ü", "Ue")
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")
    return s[:n] or "x"


AUSLOESER_ZEIT = {"scheduleTrigger", "cron", "interval"}
AUSLOESER_NACHRICHT = {"webhook", "formTrigger", "emailReadImap"}


def ist_ausloeser(t):
    k = kurz(t)
    return k.endswith("Trigger") or k in AUSLOESER_ZEIT | AUSLOESER_NACHRICHT


def bpmn_typ(node):
    k = kurz(node["type"])
    if ist_ausloeser(node["type"]):
        if k in AUSLOESER_ZEIT:
            return "start_timer"
        if k in ("manualTrigger", "executeWorkflowTrigger", "n8nTrigger"):
            return "start"
        return "start_message"
    if k in ("if", "switch", "filter"):
        return "xor"
    if k == "merge":
        return "and"
    if k == "stopAndError":
        return "end_error"
    if k == "executeWorkflow":
        return "call"
    if k == "wait":
        return "event_timer"
    if k in ("respondToWebhook", "emailSend", "telegram", "gmail", "sendEmail"):
        return "send"
    if k in ("code", "function", "functionItem", "set", "itemLists", "splitOut", "aggregate", "sort", "limit",
             "removeDuplicates", "dateTime", "crypto", "html", "xml", "markdown", "splitInBatches", "renameKeys",
             "summarize", "compareDatasets", "noOp", "extractFromFile", "convertToFile", "moveBinaryData"):
        return "task" if k == "noOp" else "script"
    return "service"


def bahn(node, cfg):
    k = kurz(node["type"])
    p = node.get("parameters", {})
    cred = " ".join(v.get("name", "") for v in (node.get("credentials") or {}).values() if isinstance(v, dict))
    if k == "ssh":
        for teil, name in cfg["ssh_lanes"].items():
            if teil in cred:
                return name
        return f"SSH {cred[:30]}".strip()
    if k == "httpRequest":
        url = str(p.get("url", ""))
        m = re.search(r"https?://([^/:'\"\s}]+)", url)
        host = m.group(1) if m else ""
        if host in cfg["hosts"]:
            return cfg["hosts"][host]
        return f"Web {host}" if host else "HTTP (Adresse aus Ausdruck)"
    if k in ("postgres",):
        return "Postgres"
    if k in ("emailSend", "emailReadImap", "imap", "sendEmail") or "imap" in node["type"].lower():
        return "Mail-Server"
    if k in ("telegram", "telegramTrigger"):
        return "Telegram"
    if k in ("stripe", "stripeTrigger"):
        return "Stripe"
    return cfg["n8n_lane"]


def ausgang_name(node, idx, anzahl):
    k = kurz(node["type"])
    if node.get("onError") == "continueErrorOutput" and idx == anzahl - 1 and anzahl > 1:
        return "Fehler"
    if k == "if":
        return ["ja", "nein"][idx] if idx < 2 else f"Ausgang {idx}"
    if k == "filter":
        return ["behalten", "verworfen"][idx] if idx < 2 else ""
    if k == "switch":
        p = node.get("parameters", {})
        regeln = (p.get("rules") or {}).get("values") or (p.get("rules") or {}).get("rules") or []
        if idx < len(regeln) and isinstance(regeln[idx], dict) and regeln[idx].get("outputKey"):
            return str(regeln[idx]["outputKey"])
        return "sonst" if idx == len(regeln) else f"Fall {idx + 1}"
    if k == "splitInBatches":
        return ["fertig", "Schleife"][idx] if idx < 2 else ""
    return "" if anzahl == 1 else f"Ausgang {idx + 1}"


def zeitplan_text(p):
    r = p.get("rule") or {}
    teile = []
    for iv in r.get("interval", []) if isinstance(r, dict) else []:
        if iv.get("field") == "cronExpression":
            teile.append(f"cron {iv.get('expression')}")
        else:
            teile.append(", ".join(f"{k}={v}" for k, v in iv.items()))
    if p.get("cronExpression"):
        teile.append(f"cron {p['cronExpression']}")
    if p.get("triggerTimes"):
        teile.append(json.dumps(p["triggerTimes"], ensure_ascii=False))
    return "; ".join(teile) or "Zeitplan (Standard)"


def ausloeser_text(node):
    k, p = kurz(node["type"]), node.get("parameters", {})
    if k in AUSLOESER_ZEIT:
        return zeitplan_text(p)
    if k == "webhook":
        return f"Webhook {p.get('httpMethod', 'GET')} /webhook/{p.get('path', '')}"
    if k == "formTrigger":
        return f"Formular /form/{p.get('path', node.get('webhookId', ''))}"
    if k == "executeWorkflowTrigger":
        return "Aufruf aus anderem Ablauf"
    if k == "errorTrigger":
        return "Fehler in einem anderen Ablauf (errorWorkflow)"
    if k == "manualTrigger":
        return "Hand-Start im Editor"
    return k


# ---------------------------------------------------------------- Graph -> Spezifikation

def graph(wf):
    nodes = {n["name"]: n for n in wf.get("nodes", []) if kurz(n["type"]) != "stickyNote"}
    kanten, nicht_haupt = [], set()
    for quelle, arten in (wf.get("connections") or {}).items():
        for art, ausgaenge in arten.items():
            for idx, ziele in enumerate(ausgaenge or []):
                for z in ziele or []:
                    if art == "main":
                        kanten.append((quelle, idx, len(ausgaenge), z["node"]))
                    else:
                        nicht_haupt.add(quelle)   # KI-Unterknoten (Modell, Speicher, Werkzeug)
    return nodes, [k for k in kanten if k[0] in nodes and k[3] in nodes], nicht_haupt


def spezifikation(wf, cfg):
    n8n_lane = cfg["n8n_lane"]
    nodes, kanten, unterknoten = graph(wf)
    aus = {n: [] for n in nodes}
    for q, i, a, z in kanten:
        aus[q].append(z)
    starts = [n for n, d in nodes.items() if ist_ausloeser(d["type"])]
    ein = {n: 0 for n in nodes}
    for q, i, a, z in kanten:
        ein[z] += 1
    kuenstlich = None
    if not starts:
        wurzeln = [n for n in nodes if ein[n] == 0 and n not in unterknoten]
        kuenstlich = wurzeln
        starts = wurzeln
    erreicht, stapel = set(), list(starts)
    while stapel:
        v = stapel.pop()
        if v in erreicht:
            continue
        erreicht.add(v)
        stapel += aus[v]
    nid = {n: f"k{i}" for i, n in enumerate(nodes)}
    spez_nodes, flows, bahnen_reihe = [], [], [n8n_lane]
    if kuenstlich:
        spez_nodes.append({"id": "start0", "type": "start", "name": "Start (ohne eigenen Auslöser)", "lane": n8n_lane})
        for w in kuenstlich:
            flows.append({"from": "start0", "to": nid[w]})
    for n, d in nodes.items():
        if n not in erreicht:
            continue
        typ = bpmn_typ(d)
        if kuenstlich and typ.startswith("start"):
            typ = "task"
        b = bahn(d, cfg)
        if b not in bahnen_reihe:
            bahnen_reihe.append(b)
        e = {"id": nid[n], "type": typ, "name": n + (" (abgeschaltet)" if d.get("disabled") else ""), "lane": b,
             "doc": kurz(d["type"])}
        if typ == "start_timer":
            e["timer"] = zeitplan_text(d.get("parameters", {}))
        if typ == "call":
            wid = d.get("parameters", {}).get("workflowId")
            e["ref"] = wid.get("value") if isinstance(wid, dict) else str(wid or "")
        spez_nodes.append(e)
    for q, i, a, z in kanten:
        if q in erreicht and z in erreicht:
            flows.append({"from": nid[q], "to": nid[z], "name": ausgang_name(nodes[q], i, a)})
    # Enden ergänzen
    hat_aus = {f["from"] for f in flows}
    for e in list(spez_nodes):
        if e["id"] not in hat_aus and not e["type"].startswith("end"):
            eid = "ende_" + e["id"]
            spez_nodes.append({"id": eid, "type": "end", "name": "", "lane": e["lane"]})
            flows.append({"from": e["id"], "to": eid})
    lanes = [{"id": f"b{i}", "name": b} for i, b in enumerate(bahnen_reihe) if any(x["lane"] == b for x in spez_nodes)]
    zu = {l["name"]: l["id"] for l in lanes}
    for e in spez_nodes:
        e["lane"] = zu[e["lane"]]
    return {"id": f"n8n_{wf['id']}", "name": wf["name"], "pool": f"n8n · {wf['name']}",
            "doc": f"Automatisch aus n8n-Workflow {wf['id']} erzeugt.", "lanes": lanes,
            "nodes": spez_nodes, "flows": flows}, sorted(set(nodes) - erreicht)


# ---------------------------------------------------------------- Technikseite

KERN = {"ssh": ["command", "cwd"], "httpRequest": ["method", "url", "sendBody", "jsonBody", "bodyParameters", "sendQuery", "queryParameters"],
        "postgres": ["operation", "query", "table"], "executeWorkflow": ["workflowId", "mode"],
        "emailSend": ["fromEmail", "toEmail", "subject"], "telegram": ["chatId", "text"],
        "if": ["conditions"], "switch": ["rules", "mode"], "filter": ["conditions"], "set": ["assignments", "values", "mode"],
        "wait": ["amount", "unit", "resume"], "webhook": ["httpMethod", "path", "responseMode"],
        "emailReadImap": ["mailbox", "postProcessAction", "options"], "stopAndError": ["errorMessage"],
        "respondToWebhook": ["respondWith", "responseBody"], "merge": ["mode"], "formTrigger": ["path", "formTitle", "formFields"]}
CODE_FELDER = ("jsCode", "pythonCode", "functionCode", "code", "query", "command")


def knoten_md(d):
    k, p = kurz(d["type"]), d.get("parameters", {})
    z = [f"### {d['name']}", "", f"- Typ: `{d['type']}` (Version {d.get('typeVersion', '?')})"]
    if d.get("disabled"):
        z.append("- **abgeschaltet**")
    creds = d.get("credentials") or {}
    for art, c in creds.items():
        if isinstance(c, dict):
            z.append(f"- Zugang: `{art}` → n8n-Zugang »{c.get('name', '')}« (ID `{c.get('id', '')}`), Wert nur in n8n")
    if d.get("onError"):
        z.append(f"- Bei Fehler: `{d['onError']}`")
    if ist_ausloeser(d["type"]):
        z.append(f"- Auslöser: {ausloeser_text(d)}")
    gezeigt = set()
    for feld in CODE_FELDER:
        v = p.get(feld)
        if isinstance(v, str) and ("\n" in v or len(v) > 100):
            sprache = {"jsCode": "javascript", "functionCode": "javascript", "pythonCode": "python",
                       "query": "sql", "command": "bash"}.get(feld, "")
            zaun = "`" * max(3, max((len(r) for r in re.findall(r"`+", v)), default=0) + 1)
            z += ["", f"`{feld}`:", f"{zaun}{sprache}", v.rstrip(), zaun]
            gezeigt.add(feld)
    rest = {f: p[f] for f in KERN.get(k, []) if f in p and f not in gezeigt}
    if not rest and k not in KERN:
        rest = {f: v for f, v in p.items() if f not in gezeigt and f not in ("options",)}
    if rest:
        txt = json.dumps(rest, ensure_ascii=False, indent=1)
        if len(txt) > 4000:
            txt = txt[:4000] + "\n… (gekürzt, vollständig in workflow.json)"
        z += ["", "```json", txt, "```"]
    return "\n".join(z)


def technik_md(wf, ordner, ungenutzt, notizen, cfg):
    nodes, kanten, _ = graph(wf)
    ausl = [ausloeser_text(d) for d in nodes.values() if ist_ausloeser(d["type"])]
    s = wf.get("settings") or {}
    tags = ", ".join(t.get("name", "") for t in wf.get("tags") or [])
    z = [f"# {wf['name']}", "",
         "> Automatisch erzeugt von `n8n_export.py`. Nicht von Hand ändern, der nächste Lauf überschreibt die Datei. "
         "Eigene Erläuterungen gehören in `zweck.md` im selben Ordner.", "",
         "| Feld | Wert |", "|---|---|",
         f"| n8n-ID | `{wf['id']}` |", f"| aktiv | {'ja' if wf.get('active') else 'nein'} |",
         f"| Bereich | {bereich(wf['name'], cfg)} |", f"| Tags | {tags or '-'} |",
         f"| Auslöser | {'; '.join(ausl) or '-'} |",
         f"| Fehler-Workflow | `{s.get('errorWorkflow', '-')}` |",
         f"| Erfolge speichern | {s.get('saveDataSuccessExecution', 'Standard')} |",
         f"| Knoten | {len(nodes)} |", f"| zuletzt geändert | {wf.get('updatedAt', '-')} |"]
    if cfg["editor_url"]:
        z.append(f"| Editor | {cfg['editor_url'].rstrip('/')}/workflow/{wf['id']} |")
    z += ["",
         "## Ablauf", "", "![Ablauf](ablauf.svg)", "",
         "BPMN 2.0: `ablauf.bpmn` (Camunda Modeler, bpmn.io). Import nach n8n: `workflow.json` "
         "(Zugänge danach in n8n neu zuordnen, erkannte Geheimnisse sind als «GEHEIM» ersetzt).", ""]
    if notizen:
        z += ["## Notizen im Ablauf (Sticky Notes)", ""] + [f"> {t.strip()}".replace("\n", "\n> ") + "\n" for t in notizen]
    if ungenutzt:
        z += ["## Nicht erreichbare Knoten", "", "Hängen an keinem Auslöser (Reste oder Entwürfe): " +
              ", ".join(f"`{u}`" for u in ungenutzt), ""]
    z += ["## Knoten", ""]
    # Lesereihenfolge: Breitensuche ab Auslösern
    aus = {n: [] for n in nodes}
    for q, i, a, zz in kanten:
        aus[q].append(zz)
    reihe, schlange = [], [n for n, d in nodes.items() if ist_ausloeser(d["type"])]
    while schlange:
        v = schlange.pop(0)
        if v in reihe:
            continue
        reihe.append(v)
        schlange += aus[v]
    reihe += [n for n in nodes if n not in reihe]
    for n in reihe:
        z += [knoten_md(nodes[n]), ""]
    (ordner / "technik.md").write_text("\n".join(z), encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- Hauptlauf

def alte_dateien(basis):
    """Liste der Dateien aus dem letzten Lauf. Bricht ab, wenn der Ordner nicht von diesem Werkzeug stammt."""
    if basis.is_symlink() or (basis.exists() and not basis.is_dir()):
        raise Abbruch(f"{basis} ist kein normaler Ordner")
    if not basis.exists() or not any(basis.iterdir()):
        return []
    marke = basis / MARKER
    if not marke.is_file():
        raise Abbruch(f"{basis} ist nicht leer und enthält keine Markerdatei {MARKER}. "
                      "Der Ordner stammt nicht von diesem Werkzeug, es wurde nichts geändert.")
    try:
        inhalt = json.loads(marke.read_text(encoding="utf-8"))
        dateien = inhalt["files"]
        gueltig = inhalt["tool"] == TOOL and isinstance(dateien, list) and all(isinstance(d, str) for d in dateien)
    except (ValueError, KeyError, TypeError):
        gueltig = False
    if not gueltig:
        raise Abbruch(f"Markerdatei {marke} ist unlesbar, es wurde nichts geändert")
    wurzel = basis.resolve()
    for d in dateien:
        if wurzel not in (basis / d).resolve().parents:
            raise Abbruch(f"Markerdatei {marke} zeigt aus dem Ordner hinaus ({d}), es wurde nichts geändert")
    return dateien


def marker_schreiben(basis, dateien):
    (basis / MARKER).write_text(json.dumps({"tool": TOOL, "files": sorted(dateien)}, ensure_ascii=False, indent=1),
                                encoding="utf-8", newline="\n")


def uebernehmen(neu, basis, katalog):
    """Ersetzt die Dateien des letzten Laufs durch die neuen. Alles andere im Ordner bleibt liegen."""
    alt = alte_dateien(basis)
    neue = [p.relative_to(neu).as_posix() for p in neu.rglob("*") if p.is_file()]
    eigene = {os.path.normcase(d) for d in alt}
    fremd = [d for d in neue if os.path.normcase(d) not in eigene and (basis / d).exists()]
    if fremd:
        raise Abbruch(f"{basis / fremd[0]} stammt nicht von diesem Werkzeug und würde überschrieben, es wurde nichts geändert")
    wurzel = basis.resolve()
    for d in neue:   # Bereichsordner kann ein Link nach außen sein
        if wurzel not in (basis / d).resolve().parents:
            raise Abbruch(f"{basis / d} liegt über einen Link außerhalb von {basis}, es wurde nichts geändert")
    alte_notizen = list(basis.rglob("zweck.md"))
    for notiz in alte_notizen:
        if wurzel not in notiz.resolve().parents:
            raise Abbruch(f"{notiz} liegt über einen Link außerhalb von {basis}, es wurde nichts geändert")
    basis.mkdir(parents=True, exist_ok=True)
    marker_schreiben(basis, set(alt) | set(neue))   # gilt auch, wenn der Lauf ab hier abbricht
    # von Hand geschriebene zweck.md mitnehmen, wenn der Workflow umbenannt wurde
    orte = {slug(e["id"]): basis / e["pfad"] / "zweck.md" for e in katalog if e.get("pfad")}
    for notiz in alte_notizen:
        ziel = orte.get(notiz.parent.name.split("__")[0])
        if ziel and not ziel.exists():
            ziel.parent.mkdir(parents=True, exist_ok=True)
            notiz.rename(ziel)
    for d in alt:
        (basis / d).unlink(missing_ok=True)
        for ordner in (basis / d).parents:
            if ordner == basis or not ordner.is_dir() or any(ordner.iterdir()):
                break
            ordner.rmdir()
    for d in neue:
        (basis / d).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(neu / d, basis / d)
    marker_schreiben(basis, neue)


def erzeugen(wfs, neu, cfg):
    """Schreibt alle Workflows in den leeren Ordner neu. Gibt (katalog, bpmn_fehler, anzahl_ersetzungen) zurück."""
    katalog, fehler, gefiltert = [], [], 0
    for wf in sorted(wfs, key=lambda w: w["name"].lower()):
        wf = {k: v for k, v in wf.items() if k not in ("pinData", "staticData", "shared", "meta", "activeVersion")}
        wf, n = filtern_tief(wf)
        eintrag = {"id": wf["id"], "name": wf["name"], "aktiv": bool(wf.get("active")),
                   "bereich": bereich(wf["name"], cfg), "geaendert": wf.get("updatedAt")}
        katalog.append(eintrag)
        if ist_ausgeklammert(wf, cfg):
            eintrag["ausgeklammert"] = True
            continue
        gefiltert += n
        titel = wf["name"].split(cfg["area_separator"])[-1] if cfg["area_separator"] else wf["name"]
        ordner = neu / slug(eintrag["bereich"], 40) / f"{slug(wf['id'])}__{slug(titel)}"
        ordner.mkdir(parents=True, exist_ok=True)
        (ordner / "workflow.json").write_text(json.dumps(wf, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        notizen = [d.get("parameters", {}).get("content", "") for d in wf.get("nodes", []) if kurz(d["type"]) == "stickyNote"]
        spez, ungenutzt = spezifikation(wf, cfg)
        (ordner / "ablauf.json").write_text(json.dumps(spez, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        try:
            x, s = bauen(spez)
            (ordner / "ablauf.bpmn").write_text(x, encoding="utf-8", newline="\n")
            (ordner / "ablauf.svg").write_text(s, encoding="utf-8", newline="\n")
        except ValueError as e:
            fehler.append(f"{wf['id']} {wf['name']}: {e}")
        technik_md(wf, ordner, ungenutzt, notizen, cfg)
        nodes, _, _ = graph(wf)
        eintrag.update({"pfad": ordner.relative_to(neu).as_posix(), "knoten": len(nodes),
                        "ausloeser": [ausloeser_text(d) for d in nodes.values() if ist_ausloeser(d["type"])],
                        "ruft_auf": sorted({(d.get("parameters", {}).get("workflowId") or {}).get("value", "")
                                            if isinstance(d.get("parameters", {}).get("workflowId"), dict)
                                            else str(d.get("parameters", {}).get("workflowId", ""))
                                            for d in nodes.values() if kurz(d["type"]) == "executeWorkflow"} - {""}),
                        "fehler_workflow": (wf.get("settings") or {}).get("errorWorkflow"),
                        "ssh_befehle": [str(d.get("parameters", {}).get("command", ""))[:300]
                                        for d in nodes.values() if kurz(d["type"]) == "ssh"]})
    (neu / "katalog.json").write_text(json.dumps(katalog, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    return katalog, fehler, gefiltert


def lauf(args):
    cfg = dict(STANDARD)
    if args.config:
        cfg.update(json.loads(Path(args.config).read_text(encoding="utf-8-sig")))
    ziel = Path(args.out)
    basis = ziel / "n8n"
    alte_dateien(basis)   # vor dem Abruf prüfen, ob der Zielordner uns gehört
    if args.input:
        daten = json.loads(Path(args.input).read_text(encoding="utf-8-sig"))
        wfs = daten if isinstance(daten, list) else daten["data"] if "data" in daten else [daten]
    else:
        wfs = alle_workflows(cfg)
    if not wfs:
        raise Abbruch("keine Workflows erhalten, der bisherige Stand bleibt unverändert")
    ziel.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".n8n-docs-", dir=ziel) as tmp:
        katalog, fehler, gefiltert = erzeugen(wfs, Path(tmp), cfg)
        uebernehmen(Path(tmp), basis, katalog)
    aus = sum(1 for e in katalog if e.get("ausgeklammert"))
    akt = sum(1 for e in katalog if e["aktiv"] and not e.get("ausgeklammert"))
    print(f"{len(katalog)} Workflows, {akt} aktiv, ausgeklammert {aus}, Geheimnisse ersetzt {gefiltert}, BPMN-Fehler {len(fehler)}")
    for f in fehler:
        print("  ", f)
    return 1 if fehler else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Dokumentation und BPMN-Diagramme aus n8n-Workflows erzeugen")
    ap.add_argument("--config", help="Konfigurationsdatei, siehe config.example.json")
    ap.add_argument("--out", required=True, help="Zielordner, geschrieben wird nur in den Unterordner n8n")
    ap.add_argument("--input", help="exportierte Workflow-JSON statt API (offline)")
    try:
        return lauf(ap.parse_args(argv))
    except (Abbruch, OSError, ValueError) as e:
        print(f"FEHLER: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for strom in (sys.stdout, sys.stderr):
        strom.reconfigure(errors="replace")
    sys.exit(main())

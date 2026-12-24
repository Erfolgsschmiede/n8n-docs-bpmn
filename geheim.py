"""Geheimnis-Filter: ersetzt Passwörter, Tokens und Schlüssel in Texten durch «GEHEIM».

Arbeitet nach Mustern und garantiert nichts. Namen, Mailadressen und Domains bleiben stehen.
Test: python test_geheim.py
"""
import re

MARKE = "«GEHEIM»"

# JSON-Feldnamen, deren Wert immer ersetzt wird: password, clientSecret, access_token, db_password ...
FELD = re.compile(r"(?i)(?:\w+[_-])?(?:password|passwort|passphrase|secret|clientsecret|api[_-]?key|private[_-]?key|"
                  r"(?:access|refresh|auth|bearer|bot)?[_-]?token)")

# Wert eines Befehlszeilen-Passworts, mit oder ohne Anführungszeichen. Variablen, Ausdrücke und
# zusammengesetzte Texte ("PGPASSWORD=" + pw) bleiben stehen.
WERT = r"""(?!["']?(?:=?\{\{|\$|«)|["']\s*\+)("(?:\\.|[^"\\\n])+"|'[^'\n]+'|[^\s"'`;&|()<>]+)"""


def wert_ersetzen(m):
    q = m.group(2)[0] if m.group(2)[0] in "\"'" else ""
    return m.group(1) + q + MARKE + q


MUSTER = [
    # private Schlüssel als Block
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), MARKE),
    # Telegram-Bot-Token
    (re.compile(r"(?<!\d)\d{8,10}:[A-Za-z0-9_-]{30,}"), MARKE),
    # Stripe, Anthropic, OpenAI, GitHub, GitLab, Google, Slack, AWS
    (re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{8,}\b"), MARKE),
    (re.compile(r"\bwhsec_[A-Za-z0-9]{8,}\b"), MARKE),
    (re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}\b"), MARKE),
    (re.compile(r"\b(?:ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{20,}\b"), MARKE),
    (re.compile(r"\bglpat-[A-Za-z0-9_.-]{20,}"), MARKE),
    (re.compile(r"\bAIza[A-Za-z0-9_-]{30,}"), MARKE),
    (re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}\b"), MARKE),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), MARKE),
    # JWT
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b"), MARKE),
    # Bearer/Basic im Klartext
    (re.compile(r"(?i)\b(Bearer|Basic)\s+(?!\{\{|=|\$)[A-Za-z0-9._~+/=-]{16,}"), r"\1 " + MARKE),
    # Zugang in URL: scheme://nutzer:passwort@
    (re.compile(r"(://[^/\s:@\"']+):([^@\s/\"']{3,})@"), r"\1:" + MARKE + "@"),
    # Passwörter auf der Befehlszeile: sshpass -p, PGPASSWORD=, curl -u nutzer:passwort
    (re.compile(r"(\bsshpass\s+(?:-v\s+)?-p\s*)" + WERT), wert_ersetzen),
    (re.compile(r"(\bPGPASSWORD=)" + WERT), wert_ersetzen),
    (re.compile(r"""(\bcurl\b(?:\\\n|[^\n])*?\s(?:--user|-[A-Za-z]*u)[=\s]*(["'])[^:"'\n]+:)(?!\{\{|\$|«)(?:(?!\2)[^\n])+(\2)"""),
     r"\1" + MARKE + r"\3"),
    (re.compile(r"""(\bcurl\b(?:\\\n|[^\n])*?\s(?:--user|-[A-Za-z]*u)[=\s]*[^\s:"']+:)(?!\{\{|\$|«)[^\s"'`;&|()<>]+"""),
     r"\1" + MARKE),
    # Passwort mit Leerzeichen in Anführungszeichen: "password": "drei kurze worte"
    (re.compile(r"""(?i)(\b(?:[A-Za-z0-9]+[_-])*(?:password|passwort|passwd|pwd|kennwort|passphrase)["']?\s*[:=]\s*)(?=["'][^"'\n]*\s)"""
                + WERT), wert_ersetzen),
    # deutsche Namen und feste Hex-Schlüssel im Code: const KUNDE_SCHLUESSEL = 'a1b2...'
    (re.compile(r"""(?i)(\b[A-Za-z0-9_]*(?:schluessel|schlüssel|geheimnis|kennwort|secret|key|token)[A-Za-z0-9_]*\s*[:=]\s*["'])([^"'\s]{12,})(["'])"""),
     lambda m: m.group(1) + (MARKE if ist_schluesselwert(m.group(2)) else m.group(2)) + m.group(3)),
    (re.compile(r"""((?:const|let|var)\s+[A-Za-z0-9_]+\s*=\s*["'])([0-9a-fA-F]{32,})(["'])"""), r"\1" + MARKE + r"\3"),
    # eigene Kopfzeilen mit festem Wert im Code: 'X-Irgendwas': 'a1b2c3...'
    (re.compile(r"""(["']X-[A-Za-z-]+["']\s*:\s*["'])([A-Za-z0-9_\-+/=]{16,})(["'])"""),
     lambda m: m.group(1) + (MARKE if ist_schluesselwert(m.group(2)) else m.group(2)) + m.group(3)),
    (re.compile(r"""(-H\s+["']X-[A-Za-z-]+:\s*)([A-Za-z0-9_\-+/=]{16,})"""),
     lambda m: m.group(1) + (MARKE if ist_schluesselwert(m.group(2)) else m.group(2))),
    # Schlüssel = Wert / "schluessel": "wert" (Ausdrücke {{ }} und $-Variablen bleiben)
    (re.compile(r"""(?ix)
        (\b(?:password|passwort|passwd|pwd|secret|client[_-]?secret|api[_-]?key|apikey|access[_-]?token|
              auth[_-]?token|bot[_-]?token|token|x-n8n-api-key|private[_-]?key|
              [A-Za-z0-9]+[_-](?:key|token|secret|password|pass|pwd))\b
         ["']?\s*[:=]\s*["']?)
        (?!\{\{|=\{\{|\$|«|process\.env|os\.environ|<|`|~/|/home/|\\\\)
        ([^\s"'&,;{}()<>]{8,})"""), r"\1" + MARKE),
]


def ist_schluesselwert(v):
    """Fester Wert, der wie ein Schlüssel aussieht: 16+ Zeichen ohne Leerzeichen, Ziffern und Buchstaben gemischt."""
    return bool(re.fullmatch(r"[A-Za-z0-9_\-+/=.]{16,}", v)) and len(re.findall(r"\d", v)) >= 3 \
        and bool(re.search(r"[A-Za-z]", v)) and not re.fullmatch(r"[\d.]+|[a-z0-9]+([-_.][a-z0-9]+)+", v) and "/" not in v[:1]


def filtern(text):
    """Gibt (gefilterter_text, anzahl_ersetzungen) zurück."""
    if not isinstance(text, str) or not text:
        return text, 0
    n = 0
    for rx, ers in MUSTER:
        text, k = rx.subn(ers, text)
        n += k
    return text, n


def filtern_tief(obj):
    """Filtert alle Strings in einer JSON-Struktur. Gibt (obj, anzahl) zurück."""
    if isinstance(obj, str):
        return filtern(obj)
    if isinstance(obj, list):
        aus, n = [], 0
        for v in obj:
            v2, k = filtern_tief(v)
            aus.append(v2)
            n += k
        return aus, n
    if isinstance(obj, dict):
        aus, n = {}, 0
        # Kopfzeilen-Paare {"name": "X-Api-Key", "value": "..."} mit festem Wert
        if isinstance(obj.get("name"), str) and isinstance(obj.get("value"), str) and obj["value"] \
                and not obj["value"].startswith("{{") \
                and not (obj["value"].startswith("=") and "{{" in obj["value"]) \
                and (re.search(r"(?i)key|token|auth|secret|pass", obj["name"])
                     or (ist_schluesselwert(obj["value"]) and not re.search(r"(?i)id$|workflow", obj["name"]))):
            obj = dict(obj, value=MARKE)
            n += 1
        for k, v in obj.items():
            if isinstance(v, str) and FELD.fullmatch(k) \
                    and v and not v.startswith("={{") and not v.startswith("{{"):
                aus[k] = MARKE
                n += 1
                continue
            v2, j = filtern_tief(v)
            aus[k] = v2
            n += j
        return aus, n
    return obj, 0

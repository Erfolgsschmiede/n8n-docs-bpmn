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


# Freistehende Hex-Folge ab 32 Zeichen: Kommentar, createHmac('sha256', '...'), freier Text. Sie muss Ziffern und
# Buchstaben enthalten, Nullfolgen und Trennlinien bleiben. UUIDs und Fingerabdrücke mit Trennzeichen passen nicht.
HEXFOLGE = re.compile(r"(?:(?<![0-9A-Za-z])|(?<=\\[nrt]))(?:0x)?(?=[0-9]*[a-fA-F])(?=[a-fA-F]*[0-9])[0-9a-fA-F]{32,}(?![0-9A-Za-z])")
# Sichtbar bleiben Werte, vor denen direkt eine Prüfsumme ("sha256": "...", commit/...) oder ein ID-Name (zone_id) steht
PRUEFSUMME = re.compile(r"""(?i)(?:\b|_)(?:sha-?(?:1|224|256|384|512)|md5|checksum|prüfsumme|pruefsumme|digest|etag|commit)"""
                        r"""\\?["']?\s*[:=/-]\s*\\?["']?$""")
KENNUNG = re.compile(r"""([\w-]*(?:(?<![A-Za-z0-9])id|[a-z0-9]Id|[_-]id|ID|[UuGg]uid))\\?["']?\s*[:=]\s*\\?["']?$""")
GEHEIMNAME = re.compile(r"(?i)secret|sess|token|key|auth|pass|login|geheim|schl(?:ue|ü)ssel")


def bleibt_sichtbar(davor):
    """Prüft den Text direkt vor einer Hex-Folge: Prüfsumme oder ID, deren Name nicht nach Geheimnis klingt."""
    if PRUEFSUMME.search(davor):
        return True
    m = KENNUNG.search(davor)
    return bool(m) and not GEHEIMNAME.search(m.group(1))


def hex_filtern(text):
    n = 0

    def ersetzen(m):
        nonlocal n
        if bleibt_sichtbar(text[max(0, m.start() - 80):m.start()]):
            return m.group(0)
        n += 1
        return MARKE
    return HEXFOLGE.sub(ersetzen, text), n


def filtern(text):
    """Gibt (gefilterter_text, anzahl_ersetzungen) zurück."""
    if not isinstance(text, str) or not text:
        return text, 0
    n = 0
    for rx, ers in MUSTER:
        text, k = rx.subn(ers, text)
        n += k
    text, k = hex_filtern(text)
    return text, n + k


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
            # reine Hex-Werte: Prüfsummen, IDs und Auswahlfelder von n8n (__rl) bleiben
            if isinstance(v, str) and HEXFOLGE.fullmatch(v) and (bleibt_sichtbar(k + "=") or k == "value" and obj.get("__rl")):
                aus[k] = v
                continue
            v2, j = filtern_tief(v)
            aus[k] = v2
            n += j
        return aus, n
    return obj, 0

"""Test für geheim.py: python test_geheim.py (Exit 0 = gut).

Alle Werte sind erfunden. Sie werden zusammengesetzt, damit Geheimnis-Scanner hier nicht anschlagen.
"""
from geheim import MARKE, filtern, filtern_tief

HEX32 = "0a1b2c3d" * 4

SOLL_WEG = [
    "https://api.telegram.org/bot" + "1234567890" + ":AAH" + "x" * 32 + "/sendMessage",
    "sk_" + "live_" + "a1B2" * 8,
    "whsec" + "_" + "Q" * 20,
    "Authorization: Bearer " + "abcdefgh" * 4,
    "ftp://demo:" + "Beispiel123!" + "@192.0.2.10/",
    'const DEMO_KEY = "' + "abcdEFGH" + "1234ijklMNOP" + '";',
    '{"password": "' + "Beispiel" + "2026xy" + '"}',
    "api_key=" + "0123456789" + "abcdefXYZ",
    "eyJ" + "a" * 20 + "." + "b" * 20 + "." + "c" * 20,
    "-----BEGIN OPENSSH " + "PRIVATE KEY-----\nabc\n-----END OPENSSH " + "PRIVATE KEY-----",
]
# (Text, geheimer Teil): der geheime Teil muss vollständig verschwinden
SOLL_GANZ_WEG = [(vor + geheim + nach, geheim) for vor, geheim, nach in [
    ("token ", "glpat" + "-" + "aB3" * 7, " im Text"),
    ("https://maps.example.com/?k=", "AI" + "za" + "b7C" * 11 + "de", "&q=1"),
    ("sshpass -p ", "kurz1", " ssh demo@192.0.2.10"),
    ("sshpass -p '", "zwei worte", "' ssh demo@192.0.2.10"),
    ("cu" + "rl -s -u demo:", "kurz1", " https://api.example.com"),
    ("cu" + "rl -X POST \\\n  --user 'demo:", "zwei worte", "' https://api.example.com"),
    ("PGPASSWORD=", "kurz1", " psql -h 192.0.2.10"),
    ('PGPASSWORD="', "zwei worte", '" psql'),
    ('{"password": "', "drei kurze worte", '"}'),
    ("db_password = '", "Beispiel" + "2026 mit rest", "'"),
]]
SOLL_BLEIBT = [
    "sshpass -p $PW ssh demo@192.0.2.10",
    'PGPASSWORD="$PW" psql',
    'cmd = "PGPASSWORD=" + pw + " psql"',
    "curl -u {{ $json.user }}:{{ $json.pw }} https://api.example.com",
    'curl -u "$NAME:$PW" https://api.example.com:8443/x',
    "curl -s https://api.example.com:8443/x",
    "url = 'user=demo&password=' + pw + '&mode=1'",
    '"password": "={{ $json.pw }}"',
    '"token": "={{ $json.token }}"',
    "authentication: genericCredentialType",
    "Bearer {{ $credentials.key }}",
    "python3 ~/tools/report.py",
    "http://192.0.2.10:8080/api/events",
    "token = os.environ['X']",
    "password: process.env.PW",
]


def test():
    for s in SOLL_WEG:
        neu, n = filtern(s)
        assert n >= 1 and MARKE in neu, f"nicht gefiltert: {s!r} -> {neu!r}"
    for s, geheim in SOLL_GANZ_WEG:
        neu, n = filtern(s)
        assert n >= 1 and neu == s.replace(geheim, MARKE), f"nicht ganz gefiltert: {s!r} -> {neu!r}"
    for s in SOLL_BLEIBT:
        neu, n = filtern(s)
        assert n == 0 and neu == s, f"fälschlich gefiltert: {s!r} -> {neu!r}"
    obj, n = filtern_tief({"a": [{"password": "x1y2z3w4"}], "token": "={{ $json.t }}", "b": "sk_" + "live_" + "Z" * 24})
    assert obj["a"][0]["password"] == MARKE and obj["token"] == "={{ $json.t }}" and MARKE in obj["b"] and n == 2
    obj, n = filtern_tief([{"name": "X-Api-Key", "value": "abc123def456"}, {"name": "Authorization", "value": "={{ $json.a }}"}])
    assert obj[0]["value"] == MARKE and obj[1]["value"] == "={{ $json.a }}" and n == 1
    felder = ("client_secret", "clientSecret", "access_token", "refreshToken", "passphrase", "db_password", "apiKey")
    for feld in felder:
        obj, n = filtern_tief({feld: "kurzer wert"})
        assert obj[feld] == MARKE and n == 1, feld
    assert filtern_tief({"maxTokens": "500", "tokenize": "words", "keyName": "id"})[1] == 0
    neu, n = filtern('{"clientSecret":"demowert99"}')
    assert "demowert99" not in neu and n == 1, neu
    # "=" leitet in n8n einen Ausdruck ein, ohne {{ }} ist es trotzdem ein fester Wert
    obj, n = filtern_tief([{"name": "X-Api-Key", "value": "=abc123def456"}, {"name": "Authorization", "value": "=Bearer {{ $json.a }}"}])
    assert obj[0]["value"] == MARKE and obj[1]["value"] == "=Bearer {{ $json.a }}" and n == 1, obj
    obj, n = filtern_tief([{"name": "X-Demo", "value": HEX32},
                           {"name": "Content-Type", "value": "application/json"},
                           {"name": "X-Source", "value": "example-daily-sync"}])
    assert obj[0]["value"] == MARKE and obj[1]["value"] == "application/json" and obj[2]["value"] == "example-daily-sync", obj
    neu, n = filtern("headers: {'X-Demo': '" + HEX32 + "'}")
    assert MARKE in neu and n == 1, neu
    neu, n = filtern("const DEMO_SCHLUESSEL = '" + "ab12" * 16 + "';\nconst x = DEMO_SCHLUESSEL.startsWith('__');")
    assert MARKE in neu and "ab12ab12" not in neu and "startsWith('__')" in neu, neu
    neu, n = filtern("schluessel: 'demo-link-v2'")
    assert "demo-link-v2" in neu, neu
    # freistehende Hex-Folgen ab 32 Zeichen, auch ohne Feldnamen
    lang = "0a1b2c3d" * 8
    for vor, nach in (("// config.json is replaced, ", " by the link key"), ("createHmac('sha256', '", "').update(id)"),
                      ('hashlib.sha256("', '")'), ("https://example.com/run?k=", "&q=1"), ("freier Text ", "."),
                      ("a\\n", "\\nb"), ("private 0x", ""), ("PHPSESSID=", ""), ('"session_id": "', '"'), ("key_id=", "")):
        for wert in (HEX32, lang, lang.upper()):
            neu, n = filtern(vor + wert + nach)
            assert wert not in neu and MARKE in neu and neu.endswith(nach) and n == 1, (vor, neu)
    assert filtern("private 0x" + lang)[0] == "private " + MARKE
    # Prüfsummen, IDs, UUIDs, Fingerabdrücke und Nullfolgen bleiben lesbar
    for s in ('"sha256": "' + lang + '"', "image@sha256:" + lang, "Blob sha256-" + lang, '\\"md5\\": \\"' + HEX32 + '\\"',
              "https://git.example.com/demo/commit/" + "0a1b2c3d" * 5, '"zone_id": "' + HEX32 + '"', "instanceId: " + lang,
              "123e4567-e89b-12d3-a456-426614174000", ":".join(["0a"] * 32), "0" * 40, "a" * 40, "0a1b2c3d" * 3,
              "g" + HEX32, "x" + lang + "z"):
        assert filtern(s) == (s, 0), f"fälschlich gefiltert: {s!r} -> {filtern(s)}"
    obj, n = filtern_tief({"instanceId": lang, "sha256": lang, "note": lang, "session_id": lang,
                           "pageId": {"__rl": True, "value": HEX32, "mode": "id"}, "other": {"value": HEX32}})
    assert obj == {"instanceId": lang, "sha256": lang, "note": MARKE, "session_id": MARKE,
                   "pageId": {"__rl": True, "value": HEX32, "mode": "id"}, "other": {"value": MARKE}} and n == 3, obj
    # dokumentierte Grenze: Namen, Mailadressen und Domains bleiben stehen
    text = "Mail an jane.doe@example.com über shop.example.com"
    assert filtern(text) == (text, 0)


if __name__ == "__main__":
    test()
    print("ok")

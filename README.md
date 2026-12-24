# n8n-docs-bpmn

Generates documentation for the workflows of an n8n instance: one folder per workflow with a BPMN 2.0 diagram, an SVG, a Markdown page and a redacted JSON export. It uses only the Python standard library.

> **Warning: the output is not safe to publish as it is.**
> The filter replaces credentials that match known patterns. It guarantees nothing and can miss secrets.
> Names, mail addresses, domains, IP addresses, credential names, code and customer data in your workflows stay in the output.
> Read every file before you share it.

## What it does

The exporter reads all workflows through the n8n REST API. It sends GET requests only and changes nothing in n8n.

```
<out>/n8n/
  .n8n-docs-bpmn.json        marker file, lists every generated file
  katalog.json               index of all workflows
  <area>/<id>__<name>/
    workflow.json            redacted export
    ablauf.json              process specification
    ablauf.bpmn              BPMN 2.0 XML
    ablauf.svg               the same diagram as an image
    technik.md               triggers, settings, nodes and code
    zweck.md                 optional, written by you
```

Generated pages, messages and code comments are in German.

`bpmn.py` also works on its own: JSON in, BPMN and SVG out. The format is described in [SPECIFICATION.md](SPECIFICATION.md).

## Installation

Tested with Python 3.12 and 3.14. Copy or clone this folder, there is nothing else to install.

1. Copy `config.example.json` to `config.json` and adjust it.
2. Create an API key in n8n and put it into the environment variable `N8N_API_KEY`. The tool does not read the key from any file.

```
export N8N_API_KEY=...            # PowerShell: $env:N8N_API_KEY = "..."
python n8n_export.py --config config.json --out docs
```

| Setting | Meaning |
|---|---|
| `api_url` | API address including `/api/v1` |
| `editor_url` | base address for links to the editor, empty for no link |
| `n8n_lane` | name of the lane for nodes that run inside n8n |
| `hosts` | host name or IP in HTTP nodes mapped to a lane name |
| `ssh_lanes` | part of an SSH credential name mapped to a lane name |
| `area_separator` | splits "Area · Name" into the area folder and the title |
| `default_area` | area for workflows without a separator in the name |
| `exclude_ids`, `exclude_name_contains` | workflows to skip. Their name and ID still appear in `katalog.json` |

Exit codes: 0 success, 1 at least one diagram could not be built, 2 aborted.

## Example

The example workflow is invented and needs no n8n instance:

```
python n8n_export.py --config config.example.json --input examples/workflow.json --out examples/output
```

![Example diagram](examples/output/n8n/Shop/DEMO000000000001__Order_intake/ablauf.svg)

Result: [examples/output/n8n](examples/output/n8n)

## What gets deleted

A new run replaces the files of the previous run in `<out>/n8n`. The marker file lists these files, and only these are deleted. Changes you made to them are lost.

- If the folder is not empty and has no valid marker file, the tool stops and changes nothing.
- If a file of yours is in the way of a generated file, the tool stops and changes nothing.
- If a folder inside `<out>/n8n` is a link that leads outside, the tool stops and changes nothing.
- Your other files stay. A `zweck.md` moves along when a workflow is renamed and stays where it is when the workflow is gone.

## Tests

The tests run offline and never contact an n8n instance.

```
python test_bpmn.py
python test_geheim.py
python test_export.py
```

## Limits

- The redaction works by pattern, see the warning above. Short passwords, unusual formats, secrets inside free text and fixed values inside `{{ }}` expressions can remain.
- Hex strings of 32 or more characters are replaced anywhere in the text. Checksums and IDs stay only if a label such as `sha256`, `commit` or `zone_id` stands directly before them. A checksum without such a label is replaced too.
- The diagram shows how nodes are connected. It is documentation, not an executable BPMN process.
- Every merge node is drawn as a parallel gateway, and schedules are written as plain text instead of ISO 8601.
- Sub-nodes of AI nodes (model, memory, tool) are not drawn. They are listed in `technik.md` under unreachable nodes.
- The layout is simple. Large workflows become wide, and lines can cross or pass behind boxes.
- After importing `workflow.json` into n8n you have to assign credentials again.
- Provided without support.

## Deutsch

Das Werkzeug liest alle Workflows einer n8n-Instanz über die API (nur GET) und schreibt je Workflow ein BPMN-2.0-Diagramm, ein SVG, eine Technikseite und einen bereinigten Export. Der API-Schlüssel kommt nur aus der Umgebungsvariable `N8N_API_KEY`, alles andere aus `config.json`.

**Achtung:** Der Filter schwärzt Zugangsdaten nach Mustern und garantiert nichts. Namen, Mailadressen, Domains und Kundendaten bleiben stehen. Vor jeder Weitergabe alle Dateien selbst prüfen.

Gelöscht werden nur Dateien, die das Werkzeug laut Markerdatei selbst angelegt hat. Fehlt die Markerdatei in einem gefüllten Zielordner, bricht der Lauf ab.

## License

MIT, see [LICENSE](LICENSE).

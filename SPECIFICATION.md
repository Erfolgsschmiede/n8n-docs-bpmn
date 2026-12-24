# Process specification (JSON) for bpmn.py

`bpmn.py` turns a JSON description of a process into BPMN 2.0 XML with diagram coordinates and an SVG.
`n8n_export.py` writes the same format as `ablauf.json` for every workflow.

    python bpmn.py path/to/process.json

Exit code 0 and two printed paths mean success. A line starting with `FEHLER` names the cause, for example a node without an outgoing flow.

## Format

```json
{
  "id": "book_loan",
  "name": "Lend a book",
  "pool": "Example library",
  "doc": "One to three sentences on what the process does.",
  "lanes": [
    {"id": "reader", "name": "Reader"},
    {"id": "desk", "name": "Front desk"}
  ],
  "nodes": [
    {"id": "s1", "type": "start_message", "name": "Request received", "lane": "reader"},
    {"id": "g1", "type": "xor", "name": "Available?", "lane": "desk"},
    {"id": "t1", "type": "user", "name": "Hand over book", "lane": "desk", "doc": "Details go here."},
    {"id": "w1", "type": "event_timer", "name": "Wait one day", "lane": "desk", "timer": "R/P1D"},
    {"id": "e1", "type": "end", "name": "Book lent", "lane": "reader"}
  ],
  "flows": [
    {"from": "s1", "to": "g1"},
    {"from": "g1", "to": "t1", "name": "yes"},
    {"from": "g1", "to": "w1", "name": "no"},
    {"from": "w1", "to": "g1"},
    {"from": "t1", "to": "e1"}
  ]
}
```

Required: `id`, `name`, `nodes`, `flows`. If `lanes` is present, every node needs a valid `lane`.

## Node types

| Type | BPMN | Use |
|---|---|---|
| `start`, `start_timer`, `start_message`, `start_signal`, `start_error` | start event | trigger |
| `end`, `end_error`, `end_message`, `end_terminate` | end event | result, abort, outgoing message |
| `event_timer`, `event_message`, `event_signal` | intermediate catch event | wait for time, message or signal |
| `event_send` | intermediate throw event | send a message without a task |
| `xor`, `and`, `or`, `event_gw` | gateway | exclusive, parallel, inclusive, event based |
| `task`, `user`, `manual` | task | general, person at a screen, manual work |
| `service`, `script`, `rule` | task | system or API, script, business rule |
| `send`, `receive` | task | send or receive a message |
| `call` | call activity | another process, `ref` holds its id |
| `sub` | sub process | drawn as a single box |

## Rules

- Every node except a start needs an incoming flow, every node except an end needs an outgoing flow.
- Name a gateway after its question and put the answers on its flows.
- Keep names short and put details into `doc`, which becomes `<bpmn:documentation>`.
- Columns follow the flow, rows follow the lanes. The order in `nodes` decides which node is placed first.
- Loops are allowed and are drawn below the other elements.
- Diagrams with more than about 25 nodes become hard to read. Split them with `call`.

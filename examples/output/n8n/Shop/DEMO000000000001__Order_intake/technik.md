# Shop · Order intake

> Automatisch erzeugt von `n8n_export.py`. Nicht von Hand ändern, der nächste Lauf überschreibt die Datei. Eigene Erläuterungen gehören in `zweck.md` im selben Ordner.

| Feld | Wert |
|---|---|
| n8n-ID | `DEMO000000000001` |
| aktiv | ja |
| Bereich | Shop |
| Tags | demo |
| Auslöser | Webhook POST /webhook/order-demo |
| Fehler-Workflow | `-` |
| Erfolge speichern | Standard |
| Knoten | 9 |
| zuletzt geändert | 2026-01-15T10:00:00.000Z |
| Editor | https://n8n.example.com/workflow/DEMO000000000001 |

## Ablauf

![Ablauf](ablauf.svg)

BPMN 2.0: `ablauf.bpmn` (Camunda Modeler, bpmn.io). Import nach n8n: `workflow.json` (Zugänge danach in n8n neu zuordnen, erkannte Geheimnisse sind als «GEHEIM» ersetzt).

## Notizen im Ablauf (Sticky Notes)

> Invented example. Checks an order, queries the stock and confirms by mail.

## Knoten

### Order received

- Typ: `n8n-nodes-base.webhook` (Version 2)
- Auslöser: Webhook POST /webhook/order-demo

```json
{
 "httpMethod": "POST",
 "path": "order-demo",
 "responseMode": "onReceived"
}
```

### Check fields

- Typ: `n8n-nodes-base.code` (Version 2)

`jsCode`:
```javascript
const o = $json.body;
const valid = Boolean(o.sku) && o.quantity > 0;
return [{ json: { ...o, valid } }];
```

### Order valid?

- Typ: `n8n-nodes-base.if` (Version 2)

```json
{
 "conditions": {
  "conditions": [
   {
    "leftValue": "={{ $json.valid }}",
    "rightValue": true,
    "operator": {
     "type": "boolean",
     "operation": "true"
    }
   }
  ]
 }
}
```

### Query stock

- Typ: `n8n-nodes-base.httpRequest` (Version 4)

```json
{
 "method": "GET",
 "url": "https://warehouse.example.com/stock?api_key=«GEHEIM»"
}
```

### Reject order

- Typ: `n8n-nodes-base.stopAndError` (Version 1)

```json
{
 "errorMessage": "Order is incomplete"
}
```

### In stock?

- Typ: `n8n-nodes-base.if` (Version 2)

```json
{
 "conditions": {
  "conditions": [
   {
    "leftValue": "={{ $json.available }}",
    "rightValue": 0,
    "operator": {
     "type": "number",
     "operation": "gt"
    }
   }
  ]
 }
}
```

### Assign order number

- Typ: `n8n-nodes-base.set` (Version 3)

```json
{
 "assignments": {
  "assignments": [
   {
    "name": "orderNumber",
    "value": "={{ $execution.id }}",
    "type": "string"
   }
  ]
 }
}
```

### Wait one hour

- Typ: `n8n-nodes-base.wait` (Version 1)

```json
{
 "amount": 1,
 "unit": "hours"
}
```

### Send confirmation

- Typ: `n8n-nodes-base.emailSend` (Version 2)
- Zugang: `smtp` → n8n-Zugang »demo mail« (ID `DEMOCRED2`), Wert nur in n8n

```json
{
 "fromEmail": "shop@example.com",
 "toEmail": "={{ $json.email }}",
 "subject": "Your order"
}
```

# Looks: colors, icons, labels, layout, sizing

A look is how a graph is drawn. Its keys are a style preset's:

- **An exploration**: the `look` argument of `create_exploration` /
  `edit_exploration` (only the keys you give change; a key given as null goes
  back to its default).
- **A context's default look** (applied when the context opens with no
  exploration, and on a case canvas whose item has no look):
  `default_behaviors.look` in `apply_config(kind="context")` — author-scoped
  tokens only, on a context the person owns and nobody else sees.

Read the context first: `describe_context` gives its node and relationship
types, properties, query templates, sources and enrichments. Use only names it
lists. Check a document with `validate_config` before `apply_config`.

## The JSON shape (your final output)

A preset is a single JSON object. Every key is optional — a missing key means
"reset that part to the tool's default":

```json
{
  "aesthetics": {
    "showArrows": true, "arrowSize": 1.0,
    "nodeOpacity": 1.0, "edgeOpacity": 0.6,
    "nodeSize": 8, "edgeWidth": 1,
    "enableMultiEdgeCurvature": true,
    "showNodeLabels3D": true, "showEdgeLabels3D": true,
    "nodeLabelSize3D": 10, "edgeLabelSize3D": 5,
    "nodeLabelPosition3D": "right",
    "hideEmptyValues": true
  },
  "nodeTypeColors": { "Person": "#4f8cff", "Company": "#ff9f43" },
  "edgeTypeColors": { "WORKS_AT": "#9aa0a6" },
  "nodeTypeIcons": { "Person": "user", "Company": "building" },
  "edgeTypeIcons": { "WORKS_AT": "briefcase" },
  "nodePropertyIconConfigs": {
    "Person": {
      "property": "status",
      "valueIcons": { "active": "check-circle", "blocked": "ban" },
      "fallbackIcon": "user"
    }
  },
  "textFormat": {
    "defaults": {
      "nodeTemplate": "{prop:name}", "edgeTemplate": "{relationship_type}",
      "nodeTooltipTemplate": "{prop:name}{br}{prop:email}", "edgeTooltipTemplate": ""
    },
    "rules": [
      {
        "id": "rule-1", "name": "Company label", "target": "node",
        "types": ["Company"], "template": "{prop:name|upper} ({prop:country})",
        "priority": 10, "enabled": true, "scope": "context"
      },
      {
        "id": "rule-2", "name": "Company tooltip", "target": "node",
        "types": ["Company"], "template": "{prop:name}{br}{prop:country}",
        "priority": 10, "enabled": true, "scope": "context", "surface": "tooltip"
      }
    ]
  },
  "layout_algorithm": "force",
  "visual_mapping": {
    "nodeSize": { "metricId": "__builtin_degree", "minSize": 4, "maxSize": 20, "scale": "linear" },
    "edgeWeight": { "metricId": null, "minWeight": 1, "maxWeight": 4, "scale": "linear" },
    "enableRealTimeUpdates": true
  },
  "property_visibility": { "nodeProperties": ["name", "email"], "edgeProperties": null }
}
```

Field rules:
- Type-keyed maps (`nodeTypeColors`, `nodeTypeIcons`, `edgeTypeColors`,
  `edgeTypeIcons`, `nodePropertyIconConfigs`) use the **exact type names**
  listed below as keys. Colors are hex strings. Icons must be one of the names
  under "Icon names" below; any other name draws no icon.
- `textFormat` templates use `{prop:<column>}` for a raw column, node
  built-ins `{node_id}`, `{node_type}`, edge built-ins `{edge_id}`,
  `{relationship_type}`, `{src}`, `{dst}`; modifiers chain with `|`
  (`{prop:name|upper}`, `{prop:title|truncate:30:...}`) and conditionals
  look like `{if:prop:x>10|High|Low}`. A rule's `types` empty means "all
  types". `scope` is always `"context"`. The two `*TooltipTemplate`
  fields are the hover tooltips; `""` means the tooltip shows the label, and
  `{br}` gives them extra lines. A rule's optional `surface`
  (`"label"` | `"tooltip"` | `"both"`, default `"label"`) says which
  text it overrides.
- `layout_algorithm` must be one of: `force`, `ego`, `hive`, `hierarchical`, `circular`, `grid`.
- `visual_mapping.nodeSize.metricId` / `edgeWeight.metricId` must be one of:
- `__builtin_degree` — the built-in node degree (always available)
- custom numeric metrics of this context: `custom:<id>`, where <id> is the id of a `metric_definitions` entry whose `value_type` is `number`
- `null` — no metric.
Algorithm runs (PageRank, betweenness…) get a new session-only id on every
run, so a preset cannot reference them reliably. Text/boolean custom metrics
cannot size anything.
  `scale` is `"linear"`, `"log"` or `"sqrt"`.
- `property_visibility`: `null` shows every property, `[]` hides all,
  otherwise an allowlist of column names.
- `aesthetics.hideEmptyValues`: `true` (the default) omits properties and
  metrics with no value from the details modal and the side panel. Set it to
  `false` only when the user wants to see every field, empty ones included.
- Keys you don't want to change may be omitted entirely.

## Icon names

The canvas draws only these icons (`nodeTypeIcons`, `edgeTypeIcons`,
`nodePropertyIconConfigs`); a name not listed draws nothing:

- People: `user`, `user-check`, `user-x`, `user-plus`, `user-minus`, `user-search`, `user-star`, `user-key`, `user-lock`, `user-cog`, `user-pen`, `user-round`, `users`, `users-round`, `circle-user`
- Organizations: `building`, `store`, `landmark`, `factory`, `briefcase`, `briefcase-business`
- Money: `banknote`, `banknote-down`, `banknote-up`, `banknote-x`, `coins`, `hand-coins`, `piggy-bank`
- Cards & Wallets: `credit-card`, `id-card`, `id-card-lanyard`, `card-sim`, `wallet`, `wallet-cards`, `wallet-minimal`
- Transactions: `dollar-sign`, `receipt`, `percent`, `trending-up`, `trending-down`, `arrow-left-right`, `repeat`
- Security: `shield`, `shield-alert`, `shield-ban`, `shield-check`, `shield-x`, `shield-off`, `shield-plus`, `shield-question`, `shield-user`, `shield-half`, `shield-minus`
- Fraud & Alerts: `alert-triangle`, `octagon-alert`, `ban`, `skull`, `siren`, `bug`
- Identity & Auth: `key`, `lock`, `fingerprint`, `eye`, `scan-face`
- Devices: `smartphone`, `laptop`, `monitor`, `cpu`, `wifi`
- Communication: `mail`, `phone`, `message`, `bell`, `send`
- Systems: `database`, `server`, `cloud`, `network`, `globe`, `link`
- Documents: `file-text`, `folder`, `tag`, `hash`
- Location & Time: `map-pin`, `calendar`, `clock`, `flag`
- Payments: `qr-code`, `barcode`
- Status: `check-circle`, `x-circle`, `alert-circle`, `info`
- Merchant Types: `utensils`, `coffee`, `pizza`, `beer`, `glasses`, `scissors`, `shirt`, `shopping-bag`, `shopping-cart`, `car`, `fuel`, `heart-pulse`, `stethoscope`, `graduation-cap`, `dumbbell`, `bed`, `plane`, `wrench`, `hammer`
- General: `activity`, `zap`, `search`, `scale`

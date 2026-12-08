# Edit an existing draw.io diagram

Use `inspect_drawio` with the saved document path. The result gives the page names and the selected page's editable cells. `page` defaults to the first page and also accepts an exact page name. Match the label, parent group and adjacent edge IDs to identify the intended cells. Pass those IDs to `edit_drawio` in one batch.

```json
{
  "source": "/work/method.drawio",
  "output": "/work/method-revised.drawio",
  "page": "Workflow",
  "changes": [
    {"id": "sample", "label": "Sample\n(prepared)", "x": 52, "y": 80},
    {"id": "result", "w": 140, "style": {"fillColor": "#DBEFE9", "fontColor": "#184A40"}},
    {"id": "arrow-2", "target": "result"}
  ]
}
```

- `x`, `y`, `w`, `h` set native geometry. A normal object's position is relative to its parent group. A cell marked `relative` uses draw.io's native fractional or edge-label coordinates. Move a group by its own ID to move its contents together.
- `label` replaces the entire displayed label with plain text. Supply real text and line breaks, including literal `<`, `>` and `&`. Replacing rich text drops its inline formatting. Use `style` alone to retain existing rich text.
- `style` patches individual draw.io keys such as `fillColor`, `strokeColor`, `fontColor`, `fontSize` and `strokeWidth`. Set a key to `null` to restore its inherited value.
- An edge's `source` and `target` take existing vertex IDs on that page. Moving a connected vertex keeps its attached edges. Use the endpoint fields when the connection itself changes.
- The default deliverable is an edited `.drawio` copy. If the user requests an in-place edit, `output` can point to `source`. Ordinary XML and compressed pages use the same API. Inspect the edited page to confirm the changes or render an output preview for visual comparison.

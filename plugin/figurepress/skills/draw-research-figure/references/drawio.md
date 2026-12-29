# Edit an existing draw.io diagram

After `import_figure`, check `issues` and inspect the new IDs. Edges attach to the container frame or an invisible frame in a plain group. Relative ports on boxes and ellipses can stay bound. Nonzero pixel offsets and unsupported shapes such as triangles are reported and skipped. Supported unlabelled trapezoids become polygons. Single-line labels can retain italics and scripts. Mixed fonts and sizes may change.

Use `inspect_drawio` with the saved document path. Pass `ids` to inspect selected cells only. The result gives the page names and the selected page's editable cells. `page` defaults to the first page and also accepts an exact page name. Match the label, parent group and adjacent edge IDs to identify the intended cells. Pass those IDs to `edit_drawio` in one batch. Each change can set `page` to override the default. The document is saved once after all edits succeed. Search by `query`, request selected `fields`, or use `compact:true` for a short index.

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
- `label` replaces the entire displayed label with plain text. Supply real text and line breaks, including literal `<`, `>` and `&`. Replacing rich text drops its inline formatting. For FigurePress formulas, edit the returned `runs` instead of setting `label`. For example, `{"id":"n-score","runs":[{"text":"P","italic":true},{"text":"new","script":"sub"}]}` keeps a single editable formula. Use `style` alone to retain existing rich text.
- Read edge points under `geometry`. Write them directly on the change object, e.g. `{"id":"n-edge","sourcePoint":[10,20],"via":[[40,20],[40,80]]}`. A free `sourcePoint` or `targetPoint` detaches that end. Reattach with `source` or `target`. Use `control:[x,y]` for one quadratic curve, `via` for bends, or `via:[]` to clear both.
- `style` patches individual draw.io keys such as `fillColor`, `strokeColor`, `fontColor`, `fontSize` and `strokeWidth`. Set a key to `null` to restore its inherited value.
- An edge's `source` and `target` take existing vertex IDs on that page. Moving a connected vertex keeps its attached edges. Use the endpoint fields when the connection itself changes.
- The default deliverable is an edited `.drawio` copy. If the user requests an in-place edit, `output` can point to `source`. Ordinary XML and compressed pages use the same API. Inspect the edited page to confirm the changes or render an output preview for visual comparison.

## Linked data and automatic routes

Look for `binding` on generated objects. On a bound chart group, `{"id":"n-totals","data":[{"index":1,"value":8.8}]}` changes the first value. The index starts at 1. Edit a category with `label`. Editing a linked table cell or value label directly also updates the other copies on the same page and rescales the chart bars. Use plain text for bound labels. Conflicting values in a batch cancel the edit.

Moving an endpoint or obstacle reroutes affected edges marked `route:"orthogonal"`. Supplying `via` or `control` switches that edge to manual routing. The `adjusted_connectors` field lists paths changed by the router.

To restore an explicit binding on an intact generated group, pass a change such as `{"id":"n-totals","bind":{"dataset":"weekly","role":"chart","count":3}}`. Use `table` for a two-column table, or `value` and `label` with a 1-based `index` for individual text. Group recovery uses the original FigurePress group and member IDs. Verify the intended source before linking. Run `validate_figure` to check missing parts and mismatched bar heights or baselines.

# Import an SVG reference

Use `render_svg_reference` for a local flat SVG. The importer reads the file on each call. Geometry and labels stay in document order and labels become editable text boxes. An input object's `id` becomes its scene ID. Objects without IDs receive deterministic `svg-N` names.

- Supported marks include rectangles, circles, ellipses, polygons, open polylines, straight lines, unfilled single quadratic paths (`M … Q …`), and text. Rectangles, lines and paths support equal dashes and gaps of three stroke widths. A symmetric four-point diamond becomes a native diamond. SVG circles become native ellipses. Rectangles with corner radii use the destination application's rounded-rectangle shape.
- A triangular `marker-end` with `orient="auto"`, its reference point at the tip, and a solid fill matching the stroke becomes a native arrow. Its appearance follows the destination application's arrowhead style. Straight line ends within 0.5 px of a unique cardinal port attach to that node. Other ends keep their coordinates.
- Set numeric coordinates in user units or `px`. A `viewBox` may have a nonzero origin. Its default centered, uniform scaling is applied to geometry, stroke and font sizes. Groups inherit paint and font attributes. Each group or primitive accepts a single `translate(x,y)`, `rotate(angle)` or `rotate(angle cx cy)`. Nest groups to combine transforms.
- `fill`, `stroke`, `stroke-width`, `font-size`, `font-family`, `font-weight`, `font-style` and `text-anchor` are supported as XML attributes. Use `#RRGGBB`, `#RGB`, `none` or basic color names. Text can contain plain text or child `tspan` elements, each with an explicit `x` and `y`. Text-anchor positions are preserved. Font metrics and line spacing depend on the destination application.
- Use a white page or an explicit background rectangle. The reference's transparent page is displayed on white. `defs`, `title`, `desc` and `metadata` carry no visible drawing content by themselves.

FigurePress SVGs keep primitive IDs, attached labels, text box sizes, formula spans, waypoints and connector bindings. Older exports use geometric matching for bindings. Charts and tables import as individual drawing elements.

For stylesheets, inline CSS, other transforms, gradients, clip paths, images or other path commands, import reports the unsupported element or attribute. Expand styles to presentation attributes, or redraw the affected region with the scene format and compare the result to the reference. A cached PNG preview cannot supply editable labels.

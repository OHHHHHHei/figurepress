"""FigurePress stdio MCP server. Each drawing request produces finished files."""

import json
from pathlib import Path
import sys

from render import FORMATS as OUTPUT_FORMATS, render_figure, render_file
from api import normalize_formats, validate_tool_arguments
from reference_search import PATTERNS, SOURCES, STUDIES, search_references
from themes import list_palettes


INSTRUCTIONS = (
    'For a new research figure, decide what the reader should be able to infer. '
    'Give the key evidence the clearest space: show a mechanism in action, align comparable objects, '
    'or plot observations on a common scale. Preserve uncertainty. Leave unsupported claims out. '
    'Use color for identity or emphasis and retain existing conventions on edits. '
    'For a new paper design, prioritize supplied references. Otherwise use search_references with '
    'inline_preview=true to shortlist figures. Open the selected paper, preferably the conference version. '
    'Read the figure, caption and relevant passage together. Use the visual ideas that suit the current evidence. '
    'If only a thumbnail or notes were available, say so. Verify each depicted decision against '
    'its condition, including boundary cases. Fix local errors or recompose once if the evidence is buried.'
)


def schema(properties, required):
    return {'type': 'object', 'properties': properties, 'required': required, 'additionalProperties': False}


PATH = {'type': 'string', 'description': 'Absolute local file path.'}
FORMATS = {'type': 'array', 'items': {'type': 'string', 'enum': list(OUTPUT_FORMATS)}, 'minItems': 1,
           'description': 'Defaults to drawio, pptx and svg. Choose pdf for vector output or png for a scene preview.'}
OUTPUT = {'type': 'string', 'description': 'Absolute output filename stem. Extensions are appended.'}
INLINE = {'type': 'boolean', 'description': 'Include a PNG in the MCP response when available. Defaults to true.'}
PRINT_WIDTH = {'type': 'number', 'exclusiveMinimum': 0,
               'description': 'Known final width in mm. Include print legibility and hierarchy checks.'}
REQUIRED_TEXT = {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1,
                 'description': 'Exact phrases or conditions from the source to check within single labels.'}
EVIDENCE = {'required_text': REQUIRED_TEXT, 'expected_labels': {
    'type': 'object', 'additionalProperties': {'type': 'string'}, 'minProperties': 1,
    'description': 'Map object IDs to exact labels from source material to catch misplaced values.',
}}
REVIEW = {'inline_preview': INLINE, 'target_width_mm': PRINT_WIDTH, **EVIDENCE}
SCENE = {
    'type': 'object',
    'description': (
        'Use theme "paper" for new figures. Supply items with stable id and kind. Omit width and height together '
        'to fit the canvas to content. For mixed modules use kind "group", layout "row" or "column", '
        'items, gap and align (start/center/end). In this layout labels can omit x,y,w,h. '
        'For labeled pipeline or graph nodes use fit:true. For a branching graph set layout:"layered". '
        'Explicit boxes use x,y,w,h. Use wrap:true for plain labels, radius for roundRect. Bind lines with '
        'from and to IDs and add a label. Use path with d (absolute M/L/Q/C/Z) for editable contours. '
        'Use linePlot with series [{name, dataset or values, lower?, upper?}] and optional xValues, '
        'yDomain, xLabel and yLabel. A legend can also stand alone with entries [{name, stroke, dashed}]. '
        'Other compact kinds include matrix, distribution, repeat, neuralNetwork, featureMap, attention. '
        'Use role panel, junction, annotation or accent when relevant. Optional snap and shared datasets. '
        'Optional palette: mono, focus, paired, categorical, sequential, diverging or a gallery ID ($a, $b, ...).'
    ),
}
PAGE = {'type': 'string', 'description': 'Exact draw.io page name. Defaults to the first page.'}
SLIDE = {'type': 'integer', 'minimum': 1, 'description': '1-based slide in presentation order. Defaults to 1.'}
IDS = {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1}
SELECT = {'ids': IDS, 'query': {'type': 'string', 'description': 'Case-insensitive substring of ID, name, label or cell.'},
          'fields': IDS, 'compact': {'type': 'boolean', 'description': 'Return rows with shared column names.'}}
POINT = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 2, 'maxItems': 2}
RUN = schema({'text': {'type': 'string'}, 'italic': {'type': 'boolean'}, 'script': {'enum': ['sub', 'super']}}, ['text'])
LABEL = {'label': {'type': 'string'}, 'runs': {'type': 'array', 'items': RUN, 'minItems': 1}}
DATA = schema({'index': {'type': 'integer', 'minimum': 1}, 'label': {'type': 'string'},
               'value': {'type': 'number', 'minimum': 0}}, ['index'])
BIND = schema({'dataset': {'type': 'string'}, 'role': {'enum': ['chart', 'table', 'value', 'label']},
               'count': {'type': 'integer', 'minimum': 1}, 'index': {'type': 'integer', 'minimum': 1}},
              ['dataset', 'role', 'count'])
SHAPE = {'bind': BIND, 'data': {'type': 'array', 'items': DATA, 'minItems': 1,
                  'description': 'Update a linked dataset by 1-based row index on this page.'},
         'id': {'type': 'string'}, **LABEL, **{field: {'type': 'number'} for field in ('x', 'y', 'w', 'h')}}
CHANGE = schema({**SHAPE, 'page': PAGE,
                 'sourcePoint': POINT, 'targetPoint': POINT, 'control': POINT,
                 'via': {'type': 'array', 'items': POINT, 'description': 'Bends in order. An empty list clears the route.'},
                 'style': {'type': 'object', 'description': 'Native draw.io style keys and values.'},
                 'source': {'type': 'string'}, 'target': {'type': 'string'}}, ['id'])
CELL = schema({'row': {'type': 'integer', 'minimum': 1}, 'column': {'type': 'integer', 'minimum': 1},
               **LABEL, 'style': {'type': 'object'}}, ['row', 'column'])
PPTX_CHANGE = schema({**SHAPE, 'slide': SLIDE, 'cells': {'type': 'array', 'items': CELL, 'minItems': 1},
                      'style': {'type': 'object', 'description': 'fill, stroke, strokeWidth, dashed, arrow, textColor, fontFamily, fontSize, bold, italic, align. Colors #RRGGBB. Sizes in px.'},
                      'source': {'type': ['string', 'null']}, 'target': {'type': ['string', 'null']}}, ['id'])
TOOLS = [
    {'name': 'list_palettes', 'description': 'Optional fills for peer categories with no assigned colors. Pair counts include multicolor figures. Sets match exactly. Use the ID as scene palette and $a, $b, ... in order. Keep labels and thin lines legible.',
     'inputSchema': schema({
         'kind': {'enum': ['pair', 'set'], 'description': 'Defaults to pair.'},
         'color_count': {'type': 'integer', 'minimum': 2, 'description': 'Filter complete sets by size.'},
         'offset': {'type': 'integer', 'minimum': 0},
         'limit': {'type': 'integer', 'minimum': 1, 'maximum': 10},
     }, [])},
    {'name': 'search_references', 'description': 'Search local indexes by composition. Returns paper and available PDF links. Set inline_preview=true for up to three gallery thumbnails. Open the chosen paper separately to see the original figure in context.',
     'inputSchema': schema({
         'inline_preview': {'type': 'boolean', 'default': False},
         'source': {'enum': list(SOURCES), 'description': 'gallery (default) or mechanisms.'},
         'query': {'type': 'string', 'description': 'Optional words in the title or caption.'},
         'study': {'enum': list(STUDIES), 'description': 'Built-in gallery pair with visual notes. Compare what survives (selection), what connects (paths) or what changes (comparison). Omit refresh.'},
         'pattern': {'enum': list(PATTERNS), 'description': 'Gallery figure type.'},
         'layout': {'type': 'string', 'description': 'Mechanisms layout code L01–L11.'},
         'visual': {'type': 'string', 'description': 'Mechanisms style code V01–V06.'},
         'aspect_ratio': {'type': 'number', 'exclusiveMinimum': 0, 'description': 'Prefer this width / height.'},
         'limit': {'type': 'integer', 'minimum': 1, 'maximum': 10},
         'refresh': {'type': 'boolean'},
     }, [])},
    {'name': 'figurepress_status', 'description': 'Check this live MCP process, version, tools, renderers and missing dependencies. Optionally compare with the client tool names or expected version.',
     'inputSchema': schema({'client_tools': {'type': 'array', 'items': {'type': 'string'}}, 'expected_version': {'type': 'string'}}, [])},
    {'name': 'import_figure', 'description': 'Read an editable PPTX or draw.io page into a FigurePress JSON scene, retaining supported groups, paths, formulas and linked datasets. Set all_pages for a numbered scene per page. Unsupported objects are listed in issues.',
     'inputSchema': schema({'source': PATH, 'output': OUTPUT, 'formats': FORMATS, 'slide': SLIDE, 'page': PAGE,
                            'all_pages': {'type': 'boolean'}}, ['source', 'output'])},
    {'name': 'inspect_changes', 'description': 'Compare a FigurePress scene with a manually edited PPTX or draw.io file by stable scene ID.',
     'inputSchema': schema({'source': PATH, 'native': PATH}, ['source', 'native'])},
    {'name': 'sync_scene', 'description': 'Import supported edits from a PPTX or draw.io file into a new JSON scene and regenerate selected formats.',
     'inputSchema': schema({'source': PATH, 'native': PATH, 'output': OUTPUT, 'formats': FORMATS}, ['source', 'native', 'output'])},
    {'name': 'render_figure', 'description': (
        'Build editable research figures from scene or scene_path. Compose around the key comparison, '
        'mechanism or evidence. Use shared positions and restrained emphasis. Check the returned scene '
        'preview and layout warnings before delivery.'),
     'inputSchema': schema({'scene': SCENE, 'scene_path': PATH, 'output': OUTPUT, 'formats': FORMATS, **REVIEW}, ['output'])},
    {'name': 'edit_scene', 'description': 'Patch a source scene JSON by ID and write updated JSON plus selected outputs. Use dx/dy for relative moves, text or style fields, and data for linked values. Use dataset plus data to revise a named series directly.',
     'inputSchema': schema({'source': PATH, 'output': OUTPUT, 'formats': FORMATS, **REVIEW,
                            'changes': {'type': 'array', 'minItems': 1, 'items': {
                                'type': 'object', 'properties': {
                                    'id': {'type': 'string'}, 'dataset': {'type': 'string'},
                                    'data': SHAPE['data'], 'text': {'type': 'string'},
                                    'runs': LABEL['runs'], 'fill': {'type': 'string'}, 'stroke': {'type': 'string'},
                                    **{key: {'type': 'number'} for key in ('x', 'y', 'dx', 'dy', 'w', 'h', 'fontSize')}},
                                'anyOf': [{'required': ['id']}, {'required': ['dataset', 'data']}],
                                'additionalProperties': True}}}, ['source', 'output', 'changes'])},
    {'name': 'render_svg_reference', 'description': 'Read a supported local SVG reference directly into editable objects and write the requested files.',
     'inputSchema': schema({'source': PATH, 'output': OUTPUT, 'formats': FORMATS, **REVIEW}, ['source', 'output'])},
    {'name': 'inspect_drawio', 'description': 'Read an existing native draw.io document and list pages, cells, labels, geometry, and edge terminals.',
     'inputSchema': schema({'source': PATH, 'page': PAGE, **SELECT}, ['source'])},
    {'name': 'edit_drawio', 'description': 'Edit draw.io cells by page and ID. Use bind for explicit dataset recovery on original groups or text.',
     'inputSchema': schema({'source': PATH, 'output': PATH, 'page': PAGE, 'changes': {'type': 'array', 'items': CHANGE, 'minItems': 1}}, ['source', 'output', 'changes'])},
    {'name': 'inspect_pptx', 'description': 'Read a PPTX slide, optionally by shape IDs. Returns slide count, names, text, styles, geometry in px, groups and connector IDs.',
     'inputSchema': schema({'source': PATH, 'slide': SLIDE, **SELECT}, ['source'])},
    {'name': 'edit_pptx', 'description': 'Edit shapes and data by ID across slides. Use bind for explicit dataset recovery on tables, charts or text. Save to a .pptx path.',
     'inputSchema': schema({'source': PATH, 'output': PATH, 'slide': SLIDE,
                            'infer_routes': {'type': 'boolean', 'description': 'Bind matching legacy freeform endpoints on edited slides.'},
                            'changes': {'type': 'array', 'items': PPTX_CHANGE, 'minItems': 1}}, ['source', 'output', 'changes'])},
    {'name': 'validate_figure', 'description': 'Check layout, data, fonts and paths. Supply target_width_mm for print legibility and visual hierarchy suggestions. Read only.',
     'inputSchema': schema({'scene': {'type': 'object'}, 'scene_path': PATH, 'source': PATH, 'slide': SLIDE,
                            'target_width_mm': PRINT_WIDTH, **EVIDENCE,
                            'page': PAGE, 'checks': IDS, 'limit': {'type': 'integer', 'minimum': 1}}, [])},
    {'name': 'export_document_pdf', 'description': 'Export every page or slide of a saved .drawio or .pptx document to a PDF at the specified file path.',
     'inputSchema': schema({'source': PATH, 'output': PATH}, ['source', 'output'])},
    {'name': 'render_preview', 'description': 'Fast JSON/SVG previews use in-process resvg. Native PPTX/draw.io previews reflect saved edits. Width applies before ids or region cropping.',
     'inputSchema': schema({'source': PATH, 'output': PATH, 'inline_preview': INLINE, 'mode': {'enum': ['auto', 'fast', 'native']},
                            'width': {'type': 'integer', 'minimum': 1},
                            'grayscale': {'type': 'boolean', 'description': 'Check the figure without color. Requires Pillow.'},
                            'slide': SLIDE, 'page': PAGE, 'ids': IDS, 'padding': {'type': 'number', 'minimum': 0},
                            'region': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 4, 'maxItems': 4}},
                           ['source', 'output'])},
    {'name': 'merge_scene', 'description': 'Three-way merge current JSON edits and native PPTX/draw.io edits over a common JSON base. Conflicting fields are returned without writing output.',
     'inputSchema': schema({'base': PATH, 'current': PATH, 'native': PATH, 'output': OUTPUT, 'formats': FORMATS},
                           ['base', 'current', 'native', 'output'])},
    {'name': 'preview_diff', 'description': 'Render before and after files and save a side-by-side PNG for quick visual review.',
     'inputSchema': schema({'before': PATH, 'after': PATH, 'output': PATH, 'inline_preview': INLINE, 'width': {'type': 'integer', 'minimum': 1},
                            'slide': SLIDE, 'page': PAGE}, ['before', 'after', 'output'])},
    {'name': 'figurepress_bootstrap', 'description': 'Check optional Python render dependencies, or install resvg and CairoSVG into this plugin interpreter when install is true.',
     'inputSchema': schema({'install': {'type': 'boolean'}}, [])},
]


def absolute(value, name):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError(f'{name} must be an absolute path')
    return value


def call_tool(name, args, *, review=None):
    if name == 'list_palettes':
        return list_palettes(**args)
    if name == 'search_references':
        return search_references(**args)
    if name == 'figurepress_status':
        from runtime_status import status
        return status(RUNNING_VERSION, plugin_version(), TOOLS, **args)
    if name == 'validate_figure':
        from quality import validate_figure
        for key in ('source', 'scene_path'):
            if key in args:
                absolute(args[key], key)
        return validate_figure(**args)
    if name in ('inspect_pptx', 'inspect_drawio'):
        absolute(args.get('source'), 'source')
    if name == 'inspect_pptx':
        from pptx_edit import inspect_pptx
        return inspect_pptx(**args)
    if name == 'inspect_drawio':
        from drawio_edit import inspect_diagram
        return inspect_diagram(**args)
    if name == 'inspect_changes':
        from scene_sync import inspect_changes
        return inspect_changes(absolute(args['source'], 'source'), absolute(args['native'], 'native'))
    if name == 'figurepress_bootstrap':
        from bootstrap import bootstrap
        return bootstrap(args.get('install', False))

    output = absolute(args.get('output'), 'output')
    formats = normalize_formats(args.get('formats'))
    if name == 'render_figure':
        if ('scene' in args) == ('scene_path' in args):
            raise ValueError('provide exactly one of scene or scene_path')
        if 'scene_path' in args:
            return render_file(absolute(args['scene_path'], 'scene_path'), output, formats, review=review)
        return render_figure(args['scene'], output, formats, Path(output).parent, review=review)
    if name == 'merge_scene':
        from scene_sync import merge_scene
        return merge_scene(absolute(args['base'], 'base'), absolute(args['current'], 'current'),
                           absolute(args['native'], 'native'), output, formats)
    if name == 'preview_diff':
        from visual_diff import visual_diff
        return visual_diff(absolute(args['before'], 'before'), absolute(args['after'], 'after'),
                           output, args.get('width', 1600),
                           slide=args.get('slide', 1), page=args.get('page'))
    source = absolute(args.get('source'), 'source')
    if name == 'import_figure':
        from scene_sync import write_imported_scene
        return write_imported_scene(source, output, formats, slide=args.get('slide', 1),
                                    page=args.get('page'), all_pages=args.get('all_pages', False))
    if name == 'sync_scene':
        from scene_sync import sync_scene
        return sync_scene(source, absolute(args['native'], 'native'), output, formats)
    if name == 'edit_scene':
        from scene_edit import edit_scene
        return edit_scene(source, output, args.get('changes'), formats, review=review)
    if name == 'render_svg_reference':
        return render_file(source, output, formats, svg=True, review=review)
    if name == 'edit_pptx':
        from pptx_edit import edit_pptx
        return edit_pptx(source, output, args.get('changes'), args.get('slide', 1),
                         infer_routes=args.get('infer_routes', False))
    if name == 'edit_drawio':
        from drawio_edit import edit_diagram
        return edit_diagram(source, output, args.get('changes'), args.get('page'))
    if name == 'export_document_pdf':
        from preview import export_document_pdf
        return export_document_pdf(source, output)
    from preview import render_preview
    return render_preview(**args)


def _tool_content(name, arguments):
    """Keep JSON first for text clients and append image content only for visual tools."""
    args = dict(arguments)
    inline = args.pop('inline_preview', name != 'search_references')
    if type(inline) is not bool:
        raise ValueError('inline_preview must be true or false')
    review = None
    if name in ('render_figure', 'render_svg_reference', 'edit_scene'):
        from mcp_review import SceneReview
        review = SceneReview(inline, args.pop('target_width_mm', None),
                             **{key: args.pop(key) for key in EVIDENCE if key in args})
    data = call_tool(name, args, review=review.inspect if review else None)
    content = []
    if name == 'search_references' and inline:
        from mcp_review import image_block
        from reference_search import reference_previews
        for row, image in reference_previews(data):
            content.append(image_block(image))
            row['image_index'] = len(content)
    png = review.png if review else None
    if inline and name in ('render_preview', 'preview_diff'):
        path = data.get('output') or data.get('comparison')
        if path:
            png = Path(path).read_bytes()
    if png:
        from mcp_review import image_block
        content.append(image_block(png))
    summary = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    return [{'type': 'text', 'text': summary}, *content]


def rpc_error(ident, code, message):
    return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': code, 'message': message}}


def plugin_version():
    for name in ('.codex-plugin/plugin.json', '.claude-plugin/plugin.json', 'plugin.json'):
        manifest = Path(__file__).parent / name
        if manifest.is_file():
            return json.loads(manifest.read_text(encoding='utf-8'))['version']
    return 'dev'


RUNNING_VERSION = plugin_version()


def handle(request):
    if not isinstance(request, dict) or request.get('jsonrpc') != '2.0':
        return rpc_error(None, -32600, 'expected a JSON-RPC 2.0 request')
    if 'id' not in request:
        return None
    ident, method, params = request['id'], request.get('method'), request.get('params', {})
    if not isinstance(params, dict):
        return rpc_error(ident, -32602, 'params must be an object')
    if method == 'initialize':
        versions = ('2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25')
        version = params.get('protocolVersion')
        result = {'protocolVersion': version if version in versions else versions[-1], 'capabilities': {'tools': {}},
                  'serverInfo': {'name': 'figurepress', 'version': RUNNING_VERSION}, 'instructions': INSTRUCTIONS}
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = {'tools': TOOLS}
    elif method == 'tools/call':
        name, args = params.get('name'), params.get('arguments', {})
        tool = next((tool for tool in TOOLS if tool['name'] == name), None)
        if tool is None or not isinstance(args, dict):
            return rpc_error(ident, -32602, 'unknown tool or invalid arguments')
        result = {}
        try:
            validate_tool_arguments(tool, args)
            result['content'] = _tool_content(name, args)
        except (ValueError, OSError, RuntimeError, OverflowError) as exc:
            result = {'isError': True, 'content': [{'type': 'text', 'text': str(exc)}]}
    else:
        return rpc_error(ident, -32601, f'unknown method: {method}')
    return {'jsonrpc': '2.0', 'id': ident, 'result': result}


def main():
    for line in sys.stdin.buffer:
        try:
            reply = handle(json.loads(line))
        except (ValueError, UnicodeError):
            reply = rpc_error(None, -32700, 'invalid JSON')
        if reply is not None:
            print(json.dumps(reply, ensure_ascii=True, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    main()

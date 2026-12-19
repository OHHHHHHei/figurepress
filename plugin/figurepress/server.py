"""FigurePress stdio MCP server. Each drawing request produces finished files."""

import json
from pathlib import Path
import sys

from render import FORMATS as OUTPUT_FORMATS, render_figure, render_file
from api import normalize_formats, validate_tool_arguments


def schema(properties, required):
    return {'type': 'object', 'properties': properties, 'required': required, 'additionalProperties': False}


PATH = {'type': 'string', 'description': 'Absolute local file path.'}
FORMATS = {'type': 'array', 'items': {'type': 'string', 'enum': list(OUTPUT_FORMATS)}, 'minItems': 1,
           'description': 'Defaults to drawio, pptx and svg. Choose pdf for vector output or png for a scene preview.'}
OUTPUT = {'type': 'string', 'description': 'Absolute output filename stem. Extensions are appended.'}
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
    {'name': 'figurepress_status', 'description': 'Check this live MCP process, version, tools, renderers and missing dependencies. Optionally compare with the client tool names or expected version.',
     'inputSchema': schema({'client_tools': {'type': 'array', 'items': {'type': 'string'}}, 'expected_version': {'type': 'string'}}, [])},
    {'name': 'import_figure', 'description': 'Read an editable PPTX or draw.io page into a FigurePress JSON scene, retaining supported groups, paths, formulas and linked datasets. Set all_pages for a numbered scene per page. Unsupported objects are listed in issues.',
     'inputSchema': schema({'source': PATH, 'output': OUTPUT, 'formats': FORMATS, 'slide': SLIDE, 'page': PAGE,
                            'all_pages': {'type': 'boolean'}}, ['source', 'output'])},
    {'name': 'inspect_changes', 'description': 'Compare a FigurePress scene with a manually edited PPTX or draw.io file by stable scene ID.',
     'inputSchema': schema({'source': PATH, 'native': PATH}, ['source', 'native'])},
    {'name': 'sync_scene', 'description': 'Import supported edits from a PPTX or draw.io file into a new JSON scene and regenerate selected formats.',
     'inputSchema': schema({'source': PATH, 'native': PATH, 'output': OUTPUT, 'formats': FORMATS}, ['source', 'native', 'output'])},
    {'name': 'render_figure', 'description': 'Build a complete editable scientific figure in one batch from a scene or a scene_path.',
     'inputSchema': schema({'scene': {'type': 'object', 'description': 'FigurePress width, height, items. Compact kinds: pipeline, graph (linear or layered), matrix, distribution, group, repeat, neuralNetwork, featureMap, attention. Optional snap in px and named datasets shared by tables, charts and labels.'},
                            'scene_path': PATH, 'output': OUTPUT, 'formats': FORMATS}, ['output'])},
    {'name': 'edit_scene', 'description': 'Patch a source scene JSON by ID and write updated JSON plus selected outputs. Use dx/dy for relative moves, text or style fields, and data for linked values.',
     'inputSchema': schema({'source': PATH, 'output': OUTPUT, 'formats': FORMATS,
                            'changes': {'type': 'array', 'minItems': 1, 'items': {
                                'type': 'object', 'properties': {
                                    'id': {'type': 'string'}, 'data': SHAPE['data'], 'text': {'type': 'string'},
                                    'runs': LABEL['runs'], 'fill': {'type': 'string'}, 'stroke': {'type': 'string'},
                                    **{key: {'type': 'number'} for key in ('x', 'y', 'dx', 'dy', 'w', 'h', 'fontSize')}},
                                'required': ['id'], 'additionalProperties': True}}}, ['source', 'output', 'changes'])},
    {'name': 'render_svg_reference', 'description': 'Read a supported local SVG reference directly into editable objects and write the requested files.',
     'inputSchema': schema({'source': PATH, 'output': OUTPUT, 'formats': FORMATS}, ['source', 'output'])},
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
    {'name': 'validate_figure', 'description': 'Report layout, linked data, text fit, font and connector issues without writing files. Supply scene, scene_path or a native document source.',
     'inputSchema': schema({'scene': {'type': 'object'}, 'scene_path': PATH, 'source': PATH, 'slide': SLIDE,
                            'page': PAGE, 'checks': IDS, 'limit': {'type': 'integer', 'minimum': 1}}, [])},
    {'name': 'export_document_pdf', 'description': 'Export every page or slide of a saved .drawio or .pptx document to a PDF at the specified file path.',
     'inputSchema': schema({'source': PATH, 'output': PATH}, ['source', 'output'])},
    {'name': 'render_preview', 'description': 'Fast JSON/SVG previews use in-process resvg. Native PPTX/draw.io previews reflect saved edits. Width applies before ids or region cropping.',
     'inputSchema': schema({'source': PATH, 'output': PATH, 'mode': {'enum': ['auto', 'fast', 'native']},
                            'width': {'type': 'integer', 'minimum': 1},
                            'slide': SLIDE, 'page': PAGE, 'ids': IDS, 'padding': {'type': 'number', 'minimum': 0},
                            'region': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 4, 'maxItems': 4}},
                           ['source', 'output'])},
    {'name': 'merge_scene', 'description': 'Three-way merge current JSON edits and native PPTX/draw.io edits over a common JSON base. Conflicting fields are returned without writing output.',
     'inputSchema': schema({'base': PATH, 'current': PATH, 'native': PATH, 'output': OUTPUT, 'formats': FORMATS},
                           ['base', 'current', 'native', 'output'])},
    {'name': 'preview_diff', 'description': 'Render before and after files and save a side-by-side PNG for quick visual review.',
     'inputSchema': schema({'before': PATH, 'after': PATH, 'output': {'type': 'string'}, 'width': {'type': 'integer', 'minimum': 1},
                            'slide': SLIDE, 'page': PAGE}, ['before', 'after', 'output'])},
    {'name': 'figurepress_bootstrap', 'description': 'Check optional Python render dependencies, or install resvg and CairoSVG into this plugin interpreter when install is true.',
     'inputSchema': schema({'install': {'type': 'boolean'}}, [])},
]


def absolute(value, name):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError(f'{name} must be an absolute path')
    return value


def call_tool(name, args):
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
    if name in ('import_figure', 'inspect_changes', 'sync_scene'):
        absolute(args.get('native', args.get('source')), 'native' if 'native' in args else 'source')
    if name == 'inspect_changes':
        from scene_sync import inspect_changes
        return inspect_changes(absolute(args['source'], 'source'), absolute(args['native'], 'native'))
    if name == 'import_figure':
        output = absolute(args.get('output'), 'output')
        from scene_sync import write_imported_scene
        return write_imported_scene(absolute(args['source'], 'source'), output,
                                    normalize_formats(args.get('formats')), slide=args.get('slide', 1), page=args.get('page'),
                                    all_pages=args.get('all_pages', False))
    if name == 'sync_scene':
        output = absolute(args.get('output'), 'output')
        from scene_sync import sync_scene
        return sync_scene(absolute(args['source'], 'source'), absolute(args['native'], 'native'),
                          output, normalize_formats(args.get('formats')))
    if name == 'figurepress_bootstrap':
        from bootstrap import bootstrap
        return bootstrap(args.get('install', False))
    output = absolute(args.get('output'), 'output')
    if name == 'render_figure':
        if ('scene' in args) == ('scene_path' in args):
            raise ValueError('provide exactly one of scene or scene_path')
        if 'scene_path' in args:
            return render_file(absolute(args['scene_path'], 'scene_path'), output, normalize_formats(args.get('formats')))
        return render_figure(args['scene'], output, normalize_formats(args.get('formats')), Path(output).parent)
    if name == 'merge_scene':
        from scene_sync import merge_scene
        return merge_scene(absolute(args['base'], 'base'), absolute(args['current'], 'current'),
                           absolute(args['native'], 'native'), output, normalize_formats(args.get('formats')))
    if name == 'preview_diff':
        from visual_diff import visual_diff
        return visual_diff(absolute(args['before'], 'before'), absolute(args['after'], 'after'),
                           output, args.get('width', 1600),
                           slide=args.get('slide', 1), page=args.get('page'))
    source = absolute(args.get('source'), 'source')
    if name == 'edit_scene':
        from scene_edit import edit_scene
        return edit_scene(source, output, args.get('changes'), normalize_formats(args.get('formats')))
    if name == 'render_svg_reference':
        return render_file(source, output, normalize_formats(args.get('formats')), svg=True)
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
                  'serverInfo': {'name': 'figurepress', 'version': RUNNING_VERSION}}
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
            data = call_tool(name, args)
            text = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        except (ValueError, OSError, RuntimeError, OverflowError) as exc:
            result['isError'], text = True, str(exc)
        result['content'] = [{'type': 'text', 'text': text}]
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

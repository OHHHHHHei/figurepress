"""FigurePress stdio MCP server. Each drawing request produces finished files."""

import json
from pathlib import Path
import sys

from render import FORMATS as OUTPUT_FORMATS, render_figure, render_file


def schema(properties, required):
    return {'type': 'object', 'properties': properties, 'required': required, 'additionalProperties': False}


PATH = {'type': 'string', 'description': 'Absolute local file path.'}
FORMATS = {'type': 'array', 'items': {'type': 'string', 'enum': list(OUTPUT_FORMATS)}, 'minItems': 1,
           'description': 'Defaults to drawio, pptx and svg. Choose pdf for vector output or png for a scene preview.'}
OUTPUT = {'type': 'string', 'description': 'Absolute output filename stem. Extensions are appended.'}
PAGE = {'type': 'string', 'description': 'Exact draw.io page name. Defaults to the first page.'}
SLIDE = {'type': 'integer', 'minimum': 1, 'description': '1-based slide in presentation order. Defaults to 1.'}
IDS = {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1}
POINT = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 2, 'maxItems': 2}
RUN = schema({'text': {'type': 'string'}, 'italic': {'type': 'boolean'}, 'script': {'enum': ['sub', 'super']}}, ['text'])
LABEL = {'label': {'type': 'string'}, 'runs': {'type': 'array', 'items': RUN, 'minItems': 1}}
SHAPE = {'id': {'type': 'string'}, **LABEL, **{field: {'type': 'number'} for field in ('x', 'y', 'w', 'h')}}
CHANGE = schema({**SHAPE,
                 'sourcePoint': POINT, 'targetPoint': POINT, 'control': POINT,
                 'via': {'type': 'array', 'items': POINT, 'description': 'Bends in order. An empty list clears the route.'},
                 'style': {'type': 'object', 'description': 'Native draw.io style keys and values.'},
                 'source': {'type': 'string'}, 'target': {'type': 'string'}}, ['id'])
CELL = schema({'row': {'type': 'integer', 'minimum': 1}, 'column': {'type': 'integer', 'minimum': 1},
               **LABEL, 'style': {'type': 'object'}}, ['row', 'column'])
PPTX_CHANGE = schema({**SHAPE, 'cells': {'type': 'array', 'items': CELL, 'minItems': 1},
                      'style': {'type': 'object', 'description': 'fill, stroke, strokeWidth, dashed, arrow, textColor, fontFamily, fontSize, bold, italic, align. Colors #RRGGBB. Sizes in px.'},
                      'source': {'type': ['string', 'null']}, 'target': {'type': ['string', 'null']}}, ['id'])
TOOLS = [
    {'name': 'render_figure', 'description': 'Build a complete editable scientific figure in one batch from a scene or a scene_path.',
     'inputSchema': schema({'scene': {'type': 'object', 'description': 'FigurePress width, height, items. Compact kinds: pipeline, graph, matrix, distribution, group, repeat. Optional snap in px.'},
                            'scene_path': PATH, 'output': OUTPUT, 'formats': FORMATS}, ['output'])},
    {'name': 'render_svg_reference', 'description': 'Read a supported local SVG reference directly into editable objects and write the requested files.',
     'inputSchema': schema({'source': PATH, 'output': OUTPUT, 'formats': FORMATS}, ['source', 'output'])},
    {'name': 'inspect_drawio', 'description': 'Read an existing native draw.io document and list pages, cells, labels, geometry, and edge terminals.',
     'inputSchema': schema({'source': PATH, 'page': PAGE, 'ids': IDS}, ['source'])},
    {'name': 'edit_drawio', 'description': 'Batch changes to existing draw.io cells by ID and save the .drawio document.',
     'inputSchema': schema({'source': PATH, 'output': PATH, 'page': PAGE, 'changes': {'type': 'array', 'items': CHANGE, 'minItems': 1}}, ['source', 'output', 'changes'])},
    {'name': 'inspect_pptx', 'description': 'Read a PPTX slide, optionally by shape IDs. Returns slide count, names, text, styles, geometry in px, groups and connector IDs.',
     'inputSchema': schema({'source': PATH, 'slide': SLIDE, 'ids': IDS}, ['source'])},
    {'name': 'edit_pptx', 'description': 'Batch-edit shapes, text, runs, table cells and straight connectors by ID on one slide. Save to a .pptx path.',
     'inputSchema': schema({'source': PATH, 'output': PATH, 'slide': SLIDE,
                            'changes': {'type': 'array', 'items': PPTX_CHANGE, 'minItems': 1}}, ['source', 'output', 'changes'])},
    {'name': 'export_document_pdf', 'description': 'Export every page or slide of a saved .drawio or .pptx document to a PDF at the specified file path.',
     'inputSchema': schema({'source': PATH, 'output': PATH}, ['source', 'output'])},
    {'name': 'render_preview', 'description': 'Rasterize an exported document with an installed renderer for visual review. Returns a PNG path and renderer name.',
     'inputSchema': schema({'source': PATH, 'output': PATH, 'width': {'type': 'integer', 'minimum': 1}}, ['source', 'output'])},
]


def absolute(value, name):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError(f'{name} must be an absolute path')
    return value


def call_tool(name, args):
    if name == 'inspect_pptx':
        from pptx_edit import inspect_pptx
        return inspect_pptx(absolute(args.get('source'), 'source'), args.get('slide', 1), args.get('ids'))
    if name == 'inspect_drawio':
        from drawio_edit import inspect_diagram
        return inspect_diagram(absolute(args.get('source'), 'source'), args.get('page'), args.get('ids'))
    output = absolute(args.get('output'), 'output')
    if name == 'render_figure':
        if ('scene' in args) == ('scene_path' in args):
            raise ValueError('provide exactly one of scene or scene_path')
        if 'scene_path' in args:
            return render_file(absolute(args['scene_path'], 'scene_path'), output, args.get('formats'))
        return render_figure(args['scene'], output, args.get('formats'), Path(output).parent)
    source = absolute(args.get('source'), 'source')
    if name == 'render_svg_reference':
        return render_file(source, output, args.get('formats'), svg=True)
    if name == 'edit_pptx':
        from pptx_edit import edit_pptx
        return edit_pptx(source, output, args.get('changes'), args.get('slide', 1))
    if name == 'edit_drawio':
        from drawio_edit import edit_diagram
        return edit_diagram(source, output, args.get('changes'), args.get('page'))
    if name == 'export_document_pdf':
        from preview import export_document_pdf
        return export_document_pdf(source, output)
    from preview import render_preview
    return render_preview(source, output, args.get('width', 1600))


def rpc_error(ident, code, message):
    return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': code, 'message': message}}


def plugin_version():
    for name in ('.codex-plugin/plugin.json', '.claude-plugin/plugin.json', 'plugin.json'):
        manifest = Path(__file__).parent / name
        if manifest.is_file():
            return json.loads(manifest.read_text(encoding='utf-8'))['version']
    return 'dev'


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
                  'serverInfo': {'name': 'figurepress', 'version': plugin_version()}}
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
            unknown = args.keys() - tool['inputSchema']['properties'].keys()
            if unknown:
                raise ValueError('unknown arguments: ' + ', '.join(sorted(unknown)))
            data = call_tool(name, args)
            text = json.dumps(data, ensure_ascii=False)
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

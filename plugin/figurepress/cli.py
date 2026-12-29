"""Generate editable figures from a JSON scene or an SVG reference."""

import argparse
import json
from pathlib import Path
import sys

from render import FORMATS, render_file


def _outputs(parser, *, formats_help='defaults to drawio pptx svg'):
    parser.add_argument('--output', required=True, type=Path, help='Output filename stem, e.g. out/figure')
    parser.add_argument('--formats', nargs='+', choices=FORMATS, help=formats_help)


def _page(parser):
    parser.add_argument('--slide', type=int, default=1, help='1-based PowerPoint slide number')
    parser.add_argument('--page', help='draw.io page name (first page by default)')


def _changes(parser):
    parser.add_argument('--changes', required=True, type=Path, help='JSON array of changes by object ID')


def _render(argv):
    parser = argparse.ArgumentParser(description=__doc__, epilog='Use search-references or list-palettes for ideas. '
                                     'Use edit-scene, validate, inspect-drawio, edit-drawio, inspect-pptx '
                                     'or edit-pptx to work on files. See each command with --help.')
    parser.add_argument('source', type=Path, help='scene.json, reference.svg, or a saved .drawio/.pptx for PDF export')
    parser.add_argument('--from-svg', action='store_true', help='interpret the input as SVG (automatic for .svg)')
    _outputs(parser, formats_help='defaults to drawio pptx svg for scenes and pdf for saved documents')
    args = parser.parse_args(argv)
    suffix = args.source.suffix.lower()
    if suffix in ('.drawio', '.pptx') and not args.from_svg:
        if args.formats and args.formats != ['pdf']:
            parser.error('use --formats pdf with an existing .drawio or .pptx')
        from preview import export_document_pdf
        return export_document_pdf(args.source, str(args.output) + '.pdf')
    return render_file(args.source, args.output, args.formats, svg=args.from_svg or suffix == '.svg')


def _native_command(parser, name):
    action, kind = name.split('-')
    parser.add_argument('source', type=Path, help=f'existing .{kind} file')
    if kind == 'pptx':
        from pptx_edit import edit_pptx as edit, inspect_pptx as inspect
        parser.add_argument('--slide', type=int, default=1, help='1-based slide number')
    else:
        from drawio_edit import edit_diagram as edit, inspect_diagram as inspect
        parser.add_argument('--page', help='page name (first page by default)')
    if action == 'edit':
        _changes(parser)
        parser.add_argument('--output', required=True, type=Path, help=f'output .{kind} file')
        if kind == 'pptx':
            parser.add_argument('--infer-routes', action='store_true', help='bind legacy freeform ends at unique ports')
        return edit
    parser.add_argument('--query')
    parser.add_argument('--fields', nargs='+')
    parser.add_argument('--compact', action='store_true')
    parser.add_argument('--ids', nargs='+', help='return only these object IDs')
    return inspect


def _command(parser, name):
    """Declare options for the selected command and load only its implementation."""
    if name in ('inspect-drawio', 'edit-drawio', 'inspect-pptx', 'edit-pptx'):
        return _native_command(parser, name)
    if name == 'list-palettes':
        from themes import list_palettes
        parser.add_argument('--kind', choices=('pair', 'set'), default='pair')
        parser.add_argument('--color-count', type=int, help='size of the complete color set')
        parser.add_argument('--offset', type=int, default=0)
        parser.add_argument('--limit', type=int, default=3)
        return list_palettes
    if name == 'search-references':
        from reference_search import PATTERNS, SOURCES, STUDIES, search_references
        parser.add_argument('--source', choices=SOURCES, default='gallery')
        parser.add_argument('--query', default='')
        parser.add_argument('--study', choices=STUDIES, help='compare two published figures from the gallery')
        parser.add_argument('--pattern', choices=PATTERNS)
        parser.add_argument('--layout', help='mechanisms layout code L01–L11')
        parser.add_argument('--visual', help='mechanisms visual style V01–V06')
        parser.add_argument('--aspect-ratio', type=float, help='target width divided by height')
        parser.add_argument('--limit', type=int, default=3)
        parser.add_argument('--refresh', action='store_true', help='update the selected public index from GitHub')
        return search_references
    if name == 'validate':
        from quality import CHECKS, validate_figure
        parser.add_argument('source', type=Path, help='scene.json, .svg, .drawio or .pptx')
        parser.add_argument('--checks', choices=CHECKS, nargs='+')
        parser.add_argument('--expected-labels', type=json.loads, help='JSON object mapping IDs to exact label text')
        parser.add_argument('--required-text', nargs='+', help='Phrases or conditions that must appear')
        parser.add_argument('--target-width-mm', type=float, help='Review the figure at its final width in millimetres')
        parser.add_argument('--limit', type=int, default=30)
        _page(parser)
        return validate_figure
    if name == 'edit-scene':
        from scene_edit import edit_scene
        parser.add_argument('source', type=Path)
        _changes(parser)
        _outputs(parser)
        return edit_scene
    if name == 'import-figure':
        from scene_sync import write_imported_scene
        parser.add_argument('source', type=Path)
        _outputs(parser)
        _page(parser)
        parser.add_argument('--all-pages', action='store_true', help='write one numbered scene for every native page')
        return write_imported_scene
    if name in ('inspect-changes', 'sync-scene', 'merge-scene'):
        from scene_sync import inspect_changes, merge_scene, sync_scene
        parser.add_argument('base' if name == 'merge-scene' else 'source', type=Path)
        parser.add_argument('--native', required=True, type=Path)
        if name == 'inspect-changes':
            return inspect_changes
        _outputs(parser)
        if name == 'merge-scene':
            parser.add_argument('--current', required=True, type=Path)
            return merge_scene
        return sync_scene
    if name == 'preview-diff':
        from visual_diff import visual_diff
        parser.add_argument('before', type=Path)
        parser.add_argument('after', type=Path)
        parser.add_argument('--output', required=True, type=Path)
        parser.add_argument('--width', type=int, default=1600)
        _page(parser)
        return visual_diff
    if name == 'bootstrap':
        from bootstrap import bootstrap
        parser.add_argument('--install', action='store_true', help='install optional Python render dependencies')
        return bootstrap


def _run(argv):
    name = argv[0] if argv else ''
    parser = argparse.ArgumentParser(prog=f'figurepress {name}')
    handler = _command(parser, name)
    if handler is None:
        return _render(argv)
    args = vars(parser.parse_args(argv[1:]))
    if 'changes' in args:
        args['changes'] = json.loads(args['changes'].read_text(encoding='utf-8'))
    if name == 'validate' and args['source'].suffix.lower() == '.json':
        args['scene_path'] = args.pop('source')
    return handler(**args)


def main():
    try:
        result = _run(sys.argv[1:])
    except (OSError, ValueError, RuntimeError, OverflowError) as exc:
        raise SystemExit(f'figurepress: {exc}') from None
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

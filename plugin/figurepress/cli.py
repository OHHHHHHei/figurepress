"""Generate editable figures from a JSON scene or an SVG reference."""

import argparse
import json
from pathlib import Path
import sys

from render import FORMATS, render_file
from api import normalize_formats


def _palettes(argv):
    from themes import list_palettes
    parser = argparse.ArgumentParser(prog='figurepress list-palettes')
    parser.add_argument('--kind', choices=('pair', 'set'), default='pair')
    parser.add_argument('--color-count', type=int, help='size of the complete color set')
    parser.add_argument('--offset', type=int, default=0)
    parser.add_argument('--limit', type=int, default=3)
    try:
        result = list_palettes(**vars(parser.parse_args(argv)))
    except ValueError as exc:
        parser.exit(1, f'figurepress: {exc}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _references(argv):
    from reference_search import PATTERNS, SOURCES, search_references
    parser = argparse.ArgumentParser(prog='figurepress search-references')
    parser.add_argument('--source', choices=SOURCES, default='gallery')
    parser.add_argument('--query', default='')
    parser.add_argument('--pattern', choices=PATTERNS)
    parser.add_argument('--layout', help='mechanisms layout code L01–L11')
    parser.add_argument('--visual', help='mechanisms visual style V01–V06')
    parser.add_argument('--aspect-ratio', type=float, help='target width divided by height')
    parser.add_argument('--limit', type=int, default=3)
    parser.add_argument('--refresh', action='store_true', help='update the selected public index from GitHub')
    try:
        result = search_references(**vars(parser.parse_args(argv)))
    except (OSError, ValueError) as exc:
        parser.exit(1, f'figurepress: {exc}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _validate(argv):
    from quality import CHECKS, validate_figure
    parser = argparse.ArgumentParser(prog='figurepress validate')
    parser.add_argument('source', type=Path, help='scene.json, .svg, .drawio or .pptx')
    parser.add_argument('--checks', choices=CHECKS, nargs='+')
    parser.add_argument('--target-width-mm', type=float, help='Review the figure at its final width in millimetres')
    parser.add_argument('--slide', type=int, default=1)
    parser.add_argument('--page')
    parser.add_argument('--limit', type=int, default=30)
    args = vars(parser.parse_args(argv))
    if args['source'].suffix.lower() == '.json':
        args['scene_path'] = args.pop('source')
    try:
        print(json.dumps(validate_figure(**args), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        parser.exit(1, f'figurepress: {exc}\n')


def _edit_scene(argv):
    from scene_edit import edit_scene
    parser = argparse.ArgumentParser(prog='figurepress edit-scene')
    parser.add_argument('source', type=Path)
    parser.add_argument('--changes', required=True, type=Path, help='JSON array of changes by object ID')
    parser.add_argument('--output', required=True, type=Path, help='Output stem for the JSON and rendered files')
    parser.add_argument('--formats', nargs='+', choices=FORMATS)
    args = parser.parse_args(argv)
    try:
        changes = json.loads(args.changes.read_text(encoding='utf-8'))
        result = edit_scene(args.source, args.output, changes, normalize_formats(args.formats))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f'figurepress: {exc}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _native_import(argv):
    from scene_sync import write_imported_scene
    parser = argparse.ArgumentParser(prog='figurepress import-figure')
    parser.add_argument('source', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--formats', nargs='+', choices=FORMATS)
    parser.add_argument('--slide', type=int, default=1)
    parser.add_argument('--page')
    parser.add_argument('--all-pages', action='store_true', help='write one numbered scene for every native page')
    args = parser.parse_args(argv)
    print(json.dumps(write_imported_scene(args.source, args.output, normalize_formats(args.formats),
                                          slide=args.slide, page=args.page, all_pages=args.all_pages),
                     ensure_ascii=False, indent=2))


def _merge_scene(argv):
    from scene_sync import merge_scene
    parser = argparse.ArgumentParser(prog='figurepress merge-scene')
    parser.add_argument('base', type=Path)
    parser.add_argument('--current', required=True, type=Path)
    parser.add_argument('--native', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--formats', nargs='+', choices=FORMATS)
    args = parser.parse_args(argv)
    print(json.dumps(merge_scene(args.base, args.current, args.native, args.output,
                                 normalize_formats(args.formats)),
                     ensure_ascii=False, indent=2))


def _preview_diff(argv):
    from visual_diff import visual_diff
    parser = argparse.ArgumentParser(prog='figurepress preview-diff')
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--width', type=int, default=1600)
    parser.add_argument('--slide', type=int, default=1)
    parser.add_argument('--page')
    args = parser.parse_args(argv)
    print(json.dumps(visual_diff(args.before, args.after, args.output, args.width,
                                  slide=args.slide, page=args.page), ensure_ascii=False, indent=2))


def _bootstrap(argv):
    from bootstrap import bootstrap
    parser = argparse.ArgumentParser(prog='figurepress bootstrap')
    parser.add_argument('--install', action='store_true', help='install optional Python render dependencies')
    args = parser.parse_args(argv)
    print(json.dumps(bootstrap(args.install), ensure_ascii=False, indent=2))


def _native_diff(argv):
    from scene_sync import inspect_changes
    parser = argparse.ArgumentParser(prog='figurepress inspect-changes')
    parser.add_argument('source', type=Path)
    parser.add_argument('--native', required=True, type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(inspect_changes(args.source, args.native), ensure_ascii=False, indent=2))


def _native_sync(argv):
    from scene_sync import sync_scene
    parser = argparse.ArgumentParser(prog='figurepress sync-scene')
    parser.add_argument('source', type=Path)
    parser.add_argument('--native', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--formats', nargs='+', choices=FORMATS)
    args = parser.parse_args(argv)
    print(json.dumps(sync_scene(args.source, args.native, args.output, normalize_formats(args.formats)),
                     ensure_ascii=False, indent=2))


def main():
    if sys.argv[1:2] == ['list-palettes']:
        return _palettes(sys.argv[2:])
    if sys.argv[1:2] == ['search-references']:
        return _references(sys.argv[2:])
    if sys.argv[1:2] == ['import-figure']:
        return _native_import(sys.argv[2:])
    if sys.argv[1:2] == ['inspect-changes']:
        return _native_diff(sys.argv[2:])
    if sys.argv[1:2] == ['sync-scene']:
        return _native_sync(sys.argv[2:])
    if sys.argv[1:2] == ['merge-scene']:
        return _merge_scene(sys.argv[2:])
    if sys.argv[1:2] == ['preview-diff']:
        return _preview_diff(sys.argv[2:])
    if sys.argv[1:2] == ['bootstrap']:
        return _bootstrap(sys.argv[2:])
    if sys.argv[1:2] == ['edit-scene']:
        return _edit_scene(sys.argv[2:])
    if sys.argv[1:2] == ['validate']:
        return _validate(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] in ('inspect-drawio', 'edit-drawio', 'inspect-pptx', 'edit-pptx'):
        action, kind = sys.argv[1].split('-')
        edit = action == 'edit'
        parser = argparse.ArgumentParser(prog=f'figurepress {sys.argv[1]}')
        parser.add_argument('source', type=Path, help=f'existing .{kind} file')
        if kind == 'pptx':
            from pptx_edit import edit_pptx as change, inspect_pptx as inspect
            parser.add_argument('--slide', dest='page', type=int, default=1, help='1-based slide number')
        else:
            from drawio_edit import edit_diagram as change, inspect_diagram as inspect
            parser.add_argument('--page', help='page name (first page by default)')
        if edit:
            if kind == 'pptx':
                parser.add_argument('--infer-routes', action='store_true', help='bind legacy freeform ends at unique ports')
            parser.add_argument('--changes', required=True, type=Path, help='JSON array of object edits')
            parser.add_argument('--output', required=True, type=Path, help=f'output .{kind} file')
        else:
            parser.add_argument('--query')
            parser.add_argument('--fields', nargs='+')
            parser.add_argument('--compact', action='store_true')
            parser.add_argument('--ids', nargs='+', help='return only these object IDs')
        args = parser.parse_args(sys.argv[2:])
        try:
            if edit:
                changes = json.loads(args.changes.read_text(encoding='utf-8'))
                options = {'infer_routes': args.infer_routes} if kind == 'pptx' else {}
                result = change(args.source, args.output, changes, args.page, **options)
            else:
                result = inspect(args.source, args.page, args.ids, query=args.query, fields=args.fields, compact=args.compact)
        except (OSError, ValueError) as exc:
            parser.exit(1, f'figurepress: {exc}\n')
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    parser = argparse.ArgumentParser(description=__doc__, epilog='Use search-references or list-palettes for ideas. '
                                    'Use edit-scene, validate, inspect-drawio, edit-drawio, inspect-pptx '
                                    'or edit-pptx to work on files. See each command with --help.')
    parser.add_argument('source', type=Path, help='scene.json, reference.svg, or a saved .drawio/.pptx for PDF export')
    parser.add_argument('--from-svg', action='store_true', help='interpret the input as SVG (automatic for .svg)')
    parser.add_argument('--output', required=True, type=Path, help='output filename stem, e.g. out/figure')
    parser.add_argument('--formats', nargs='+', choices=FORMATS,
                        help='defaults to drawio pptx svg for scenes and pdf for saved documents')
    args = parser.parse_args()
    try:
        suffix = args.source.suffix.lower()
        if suffix in ('.drawio', '.pptx') and not args.from_svg:
            if args.formats and args.formats != ['pdf']:
                parser.error('use --formats pdf with an existing .drawio or .pptx')
            from preview import export_document_pdf
            result = export_document_pdf(args.source, str(args.output) + '.pdf')
        else:
            result = render_file(args.source, args.output, normalize_formats(args.formats),
                                 svg=args.from_svg or suffix == '.svg')
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f'figurepress: {exc}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

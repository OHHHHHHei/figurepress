"""Generate editable figures from a JSON scene or an SVG reference."""

import argparse
import json
from pathlib import Path
import sys

from render import FORMATS, render_file


def main():
    if sys.argv[1:2] in (['inspect-drawio'], ['edit-drawio']):
        from drawio_edit import edit_diagram, inspect_diagram
        edit = sys.argv[1] == 'edit-drawio'
        parser = argparse.ArgumentParser(prog=f'figurepress {sys.argv[1]}')
        parser.add_argument('source', type=Path, help='existing .drawio file')
        parser.add_argument('--page', help='page name (first page by default)')
        if edit:
            parser.add_argument('--changes', required=True, type=Path, help='JSON array of cell edits')
            parser.add_argument('--output', required=True, type=Path, help='output .drawio file')
        args = parser.parse_args(sys.argv[2:])
        try:
            if edit:
                changes = json.loads(args.changes.read_text(encoding='utf-8'))
                result = edit_diagram(args.source, args.output, changes, args.page)
            else:
                result = inspect_diagram(args.source, args.page)
        except (OSError, ValueError) as exc:
            parser.exit(1, f'figurepress: {exc}\n')
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    parser = argparse.ArgumentParser(description=__doc__, epilog='For native .drawio files use inspect-drawio or edit-drawio. See each command with --help.')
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
            result = render_file(args.source, args.output, args.formats,
                                 svg=args.from_svg or suffix == '.svg')
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f'figurepress: {exc}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

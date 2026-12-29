"""Export native documents through locally installed PDF and PNG renderers."""

import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory


def _program(names, mac=None, windows=None):
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    candidates = []
    if mac:
        candidates.extend(base / mac for base in (Path("/Applications"), Path.home() / "Applications"))
    if windows:
        for var, prefix in (("ProgramFiles", ""), ("ProgramFiles(x86)", ""), ("LOCALAPPDATA", "Programs")):
            if os.environ.get(var):
                candidates.append(Path(os.environ[var]) / prefix / windows)
    return next((str(p) for p in candidates if p.is_file()), None)


def _run(command, renderer, result, env=None):
    run = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", env=env)
    if run.returncode or not result.is_file():
        detail = (run.stderr or run.stdout).strip() or f"no {result.suffix} produced"
        raise RuntimeError(f"{renderer} failed: {detail[-1500:]}")


def _slides_pdf(source, tmp):
    office = _program(("soffice", "libreoffice"), "LibreOffice.app/Contents/MacOS/soffice", "LibreOffice/program/soffice.exe")
    if not office:
        raise RuntimeError("PPTX export requires LibreOffice. Install it or put soffice on PATH.")
    pdf = tmp / (source.stem + ".pdf")
    env = os.environ.copy()
    if sys.platform == 'darwin' and 'FONTCONFIG_FILE' not in env and 'FONTCONFIG_PATH' not in env:
        # Headless LibreOffice can miss macOS asset fonts such as PingFang with its bundled config.
        fontconfig = shutil.which('fc-match')
        if fontconfig:
            system_config = Path(fontconfig).parent.parent / 'etc/fonts/fonts.conf'
            if system_config.is_file():
                env['FONTCONFIG_FILE'] = str(system_config)
    _run([office, "-env:UserInstallation=" + (tmp / "office-profile").as_uri(), "--headless", "--convert-to", "pdf",
          "--outdir", str(tmp), str(source)], "LibreOffice", pdf, env)
    return pdf


def _slide(source, png, width, tmp, index=0, crop=None):
    poppler = _program(("pdftoppm",))
    if not poppler:
        raise RuntimeError("PPTX previews require Poppler. Put pdftoppm on PATH.")
    pdf = _slides_pdf(source, tmp)
    page = str(index+1)
    options = []
    if crop:
        x, y, right, bottom = crop
        options = ["-x", str(x), "-y", str(y), "-W", str(right-x), "-H", str(bottom-y)]
    _run([poppler, "-f", page, "-l", page, "-scale-to-x", str(width), "-scale-to-y", "-1", *options, "-singlefile", "-png",
          str(pdf), str(png.with_suffix(""))], "Poppler", png)
    return "LibreOffice + Poppler"


def _drawio_export(source, output, options, tmp):
    drawio = _program(("drawio", "draw.io"), "draw.io.app/Contents/MacOS/draw.io", "draw.io/draw.io.exe")
    if not drawio:
        raise RuntimeError("Draw.io export requires draw.io Desktop. Install the application or put drawio on PATH.")
    _run([drawio, "--user-data-dir=" + str(tmp / "drawio-profile"), "--export", "--format", output.suffix[1:],
          *options, "--output", str(output), str(source)], "draw.io Desktop", output)


def _diagram(source, png, width, tmp, index=0):
    if index:
        # draw.io Desktop changed --page-index from zero-based to one-based. Export one page explicitly.
        from xml.etree import ElementTree as ET
        from xml_text import parse_xml, tag
        doc = parse_xml(source.read_bytes())
        pages = [n for n in doc if tag(n) == 'diagram']
        for n, page in enumerate(pages):
            if n != index:
                doc.remove(page)
        source = tmp / 'selected.drawio'
        source.write_bytes(ET.tostring(doc, encoding='utf-8'))
    _drawio_export(source, png, ["--size", "page", "--width", str(width)], tmp)
    return "draw.io Desktop"


def _svg(source, png, width):
    tool = _program(("resvg", "rsvg-convert"))
    if not tool:
        raise RuntimeError("SVG to PNG requires resvg or rsvg-convert on PATH. The source SVG also opens in a browser.")
    name = Path(tool).stem
    if name == "resvg":
        cmd = [tool, "--width", str(width), str(source), str(png)]
    else:
        cmd = [tool, "--width", str(width), "--keep-aspect-ratio", "--output", str(png), str(source)]
    _run(cmd, name, png)
    return name


def _fast_preview(source, view, png, width, crop):
    from png_export import png_from_svg
    from vector_export import svg_bytes
    if source.suffix.lower() == '.json':
        svg = svg_bytes(view)
    else:
        svg = source.read_bytes()
    png.write_bytes(png_from_svg(svg, width, crop=crop))
    return 'resvg (in-process)'


def render_preview(source, output, width=1600, *, slide=1, page=None, region=None, ids=None, padding=None,
                   mode='auto', grayscale=False) -> dict:
    """Render a native page at the requested width, optionally cropping in page coordinates."""
    if not isinstance(grayscale, bool):
        raise ValueError('grayscale must be a boolean')
    if type(width) is not int or width < 1:
        raise ValueError("preview width must be a positive integer in pixels")
    source = Path(source).expanduser().resolve(strict=True)
    target = Path(output).expanduser().resolve()
    kind = source.suffix.lower()
    if kind not in ('.pptx', '.drawio', '.svg', '.json') or target.suffix.lower() != '.png':
        raise ValueError('preview a scene JSON, .pptx, .drawio or .svg as a PNG')
    if mode not in ('auto', 'fast', 'native'):
        raise ValueError('choose auto, fast or native preview')
    fast = kind in ('.json', '.svg')
    if mode == 'fast' and not fast:
        raise ValueError('fast preview requires a scene JSON or SVG. Use native to inspect saved edits.')
    if mode == 'native' and fast:
        raise ValueError('native preview requires a PPTX or draw.io file')
    view = None
    if kind == '.json':
        from scene import normalize
        from scene_schema import load_scene
        if slide != 1 or page is not None:
            raise ValueError('a scene has only one page')
        raw, _ = load_scene(source)
        view = normalize(raw, source.parent)
        if any(item.get('src') == target for item in view['items']):
            raise ValueError('preview would overwrite a source image')
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".figurepress-", dir=target.parent) as folder:
        tmp = Path(folder)
        png = tmp / "preview.png"
        index, crop = 0, None
        if slide != 1 or page is not None or ids is not None or region is not None:
            from document_view import document_view, crop_area
            from math import floor, ceil
            view = view or document_view(source, slide=slide, page=page)
            index = view.get('page_index', slide-1)
            area = crop_area(view, region, ids, padding)
            if area:
                scale = width / view['width']
                crop = tuple(fn(v*scale) for fn, v in zip((floor, floor, ceil, ceil), area))
        if fast:
            try:
                renderer = _fast_preview(source, view, png, width, crop)
            except RuntimeError:
                if mode != 'auto' or kind != '.svg':
                    raise
                fast = False
        if kind == '.pptx':
            renderer = _slide(source, png, width, tmp, index, crop)
        elif not fast:
            renderer = _diagram(source, png, width, tmp, index) if kind == '.drawio' else _svg(source, png, width)
            if crop:
                try:
                    from PIL import Image
                except ImportError as exc:
                    raise RuntimeError('Install Pillow for draw.io and SVG region previews') from exc
                with Image.open(png) as img:
                    clipped = img.crop(crop)
                clipped.save(png)
        if grayscale:
            try:
                from PIL import Image
            except ImportError as exc:
                raise RuntimeError('Install Pillow for grayscale previews') from exc
            with Image.open(png) as img:
                gray = img.convert('LA')
            gray.save(png)
        with png.open("rb") as file:
            header = file.read(24)
        if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
            raise RuntimeError(f"{renderer} returned an unreadable PNG")
        pixel_width, pixel_height = struct.unpack(">II", header[16:24])
        png.replace(target)
    actual_mode = 'fast' if fast else 'native'
    if kind == '.svg' and not fast:
        actual_mode = 'external'
    return dict(output=str(target), renderer=renderer, width=pixel_width, height=pixel_height, mode=actual_mode)


def export_document_pdf(source, output) -> dict:
    """Export a saved draw.io document or slide deck using its print layout."""
    source = Path(source).expanduser().resolve(strict=True)
    target = Path(output).expanduser().resolve()
    kind = source.suffix.lower()
    if kind not in (".pptx", ".drawio") or target.suffix.lower() != ".pdf":
        raise ValueError("export a .pptx or .drawio source to a .pdf destination")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".figurepress-", dir=target.parent) as folder:
        tmp = Path(folder)
        if kind == ".pptx":
            pdf = _slides_pdf(source, tmp)
            renderer = "LibreOffice"
        else:
            pdf = tmp / "diagram.pdf"
            _drawio_export(source, pdf, ["--all-pages"], tmp)
            renderer = "draw.io Desktop"
        pdf.replace(target)
    return {"output": str(target), "renderer": renderer}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("--output", required=True)
    parser.add_argument("--mode", choices=("auto", "fast", "native"), default="auto")
    parser.add_argument("--width", type=int, default=1600)
    parser.add_argument("--grayscale", action="store_true")
    parser.add_argument("--slide", type=int, default=1)
    parser.add_argument("--page")
    parser.add_argument("--region", nargs=4, type=float)
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--padding", type=float)
    args = parser.parse_args()
    try:
        print(json.dumps(render_preview(**vars(args)), ensure_ascii=False))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"figurepress: {exc}\n")

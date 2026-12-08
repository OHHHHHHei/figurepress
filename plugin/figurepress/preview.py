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


def _slide(source, png, width, tmp):
    poppler = _program(("pdftoppm",))
    if not poppler:
        raise RuntimeError("PPTX previews require Poppler. Put pdftoppm on PATH.")
    pdf = _slides_pdf(source, tmp)
    _run([poppler, "-f", "1", "-l", "1", "-scale-to-x", str(width), "-scale-to-y", "-1", "-singlefile", "-png",
          str(pdf), str(png.with_suffix(""))], "Poppler", png)
    return "LibreOffice + Poppler"


def _drawio_export(source, output, options, tmp):
    drawio = _program(("drawio", "draw.io"), "draw.io.app/Contents/MacOS/draw.io", "draw.io/draw.io.exe")
    if not drawio:
        raise RuntimeError("Draw.io export requires draw.io Desktop. Install the application or put drawio on PATH.")
    _run([drawio, "--user-data-dir=" + str(tmp / "drawio-profile"), "--export", "--format", output.suffix[1:],
          *options, "--output", str(output), str(source)], "draw.io Desktop", output)


def _diagram(source, png, width, tmp):
    _drawio_export(source, png, ["--size", "page", "--width", str(width)], tmp)
    return "draw.io Desktop"


def _svg(source, png, width, tmp):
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


def render_preview(source, output, width=1600) -> dict:
    """Render the first slide/page as a PNG, returning the actual pixel dimensions."""
    if type(width) is not int or width < 1:
        raise ValueError("preview width must be a positive integer in pixels")
    source = Path(source).expanduser().resolve(strict=True)
    target = Path(output).expanduser().resolve()
    renderers = {".pptx": _slide, ".drawio": _diagram, ".svg": _svg}
    render = renderers.get(source.suffix.lower())
    if not render or target.suffix.lower() != ".png":
        raise ValueError("render a .pptx, .drawio, or .svg source to a .png destination")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".figurepress-", dir=target.parent) as folder:
        tmp = Path(folder)
        png = tmp / "preview.png"
        renderer = render(source, png, width, tmp)
        with png.open("rb") as file:
            header = file.read(24)
        if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
            raise RuntimeError(f"{renderer} returned an unreadable PNG")
        pixel_width, pixel_height = struct.unpack(">II", header[16:24])
        png.replace(target)
    return {"output": str(target), "renderer": renderer, "width": pixel_width, "height": pixel_height}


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
    parser.add_argument("--width", type=int, default=1600)
    args = parser.parse_args()
    try:
        print(json.dumps(render_preview(args.source, args.output, args.width), ensure_ascii=False))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"figurepress: {exc}\n")

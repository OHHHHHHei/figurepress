"""Local capability checks. Do not launch a desktop renderer during diagnosis."""

import shutil
import sys

from fields import _text
from preview import _program


def capabilities():
    from pdf_fonts import backend

    missing = {}
    try:
        from resvg import render, usvg
        if not callable(render) or not hasattr(usvg, 'Tree'):
            raise ImportError('incompatible resvg')
    except (ImportError, OSError):
        missing['scene_png'] = 'Install resvg==0.2.0 in the plugin interpreter (Python 3.10+).'
    try:
        backend()
    except RuntimeError as exc:
        missing['scene_pdf'] = str(exc)
    office = _program(('soffice', 'libreoffice'), 'LibreOffice.app/Contents/MacOS/soffice',
                      'LibreOffice/program/soffice.exe')
    drawio = _program(('drawio', 'draw.io'), 'draw.io.app/Contents/MacOS/draw.io', 'draw.io/draw.io.exe')
    if not office:
        missing['pptx_pdf'] = 'Install LibreOffice or put soffice on PATH.'
    if not drawio:
        missing['drawio_pdf'] = 'Install draw.io Desktop or put drawio on PATH.'
    if not shutil.which('pdftoppm'):
        missing['poppler'] = 'Install Poppler for PPTX previews.'
    try:
        from PIL import Image
    except (ImportError, OSError):
        missing['pillow'] = 'Install Pillow for native draw.io crops.'
    return dict(scene_png='scene_png' not in missing, scene_pdf='scene_pdf' not in missing,
                fast_preview='scene_png' not in missing, pptx_pdf=bool(office), drawio_pdf=bool(drawio),
                pptx_preview=bool(office and 'poppler' not in missing), drawio_preview=bool(drawio),
                drawio_crop=bool(drawio and 'pillow' not in missing)), missing


def status(running, installed, catalog, *, expected_version=None, client_tools=None):
    names = sorted(tool['name'] for tool in catalog)
    issues = []
    if running != installed:
        issues.append('The plugin on disk differs from the running process.')
    if expected_version is not None and _text(expected_version, 'expected_version') != running:
        issues.append(f'Expected {expected_version}, running {running}.')
    if client_tools is not None:
        if not isinstance(client_tools, list):
            raise ValueError('client_tools must be an array of names')
        client = {_text(t, 'tool name') for t in client_tools}
        if client != set(names):
            issues.append(f'Missing in client: {sorted(set(names)-client)}. Extra in client: {sorted(client-set(names))}.')
    available, missing = capabilities()
    result = dict(runtime_version=running, package_version=installed, python=sys.executable,
                  tools=names, capabilities=available, missing=missing, differences=issues)
    if issues:
        result['action'] = 'Restart the client or reconnect its FigurePress MCP server and refresh the tool list.'
    return result

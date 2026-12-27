"""Shared scene and layout field validation."""

import math

from xml_text import INVALID_XML_CHARS, normalize_newlines


STYLE = {'fill', 'stroke', 'strokeWidth', 'textColor', 'fontSize', 'fontFamily', 'bold', 'italic', 'align'}
ROLES = ('panel', 'junction', 'annotation', 'accent')
SCRIPT_SCALE = 0.72


def is_guide(item):
    """Unlabelled panels and junctions may intentionally share space with paths."""
    return item.get('role') in ('panel', 'junction') and not item.get('text')


def _bool(value, label):
    if not isinstance(value, bool):
        raise ValueError(f'{label} must be true or false')
    return value


def _fields(obj, allowed, where):
    if not isinstance(obj, dict):
        raise ValueError(f'{where} must be an object')
    extra = obj.keys() - allowed
    if extra:
        raise ValueError(f'{where}: unknown field(s) {", ".join(sorted(extra))}')


def _text(value, label):
    if not isinstance(value, str) or INVALID_XML_CHARS.search(value):
        raise ValueError(f'{label} must be text containing valid XML characters')
    return normalize_newlines(value)


def _number(value, label):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f'{label} must be a finite number')
    return value


def _size(value, label):
    value = _number(value, label)
    if value <= 0:
        raise ValueError(f'{label} must be positive')
    return value


def _list(value, label):
    if not isinstance(value, list) or not value:
        raise ValueError(f'{label} must be a nonempty array')
    return value


def _point(value, label):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f'{label} must be an [x,y] pair')
    return [_number(value[0], label + ' x'), _number(value[1], label + ' y')]


def _text_runs(raw, italic):
    runs = []
    for run in _list(raw, 'runs'):
        _fields(run, {'text', 'italic', 'script'}, 'text run')
        text = _text(run.get('text'), 'run text')
        if not text or '\n' in text:
            raise ValueError('runs need nonempty, single-line text')
        part = {'text': text, 'italic': _bool(run.get('italic', italic), 'run italic')}
        if 'script' in run:
            if run['script'] not in ('sub', 'super'):
                raise ValueError('run script must be sub or super')
            part['script'] = run['script']
        runs.append(part)
    return runs

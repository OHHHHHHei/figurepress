"""Versioned scene loading and small, explicit schema migrations."""

from copy import deepcopy
import json
from pathlib import Path

CURRENT_SCHEMA_VERSION = 8


def validate_version(scene):
    """Use the same supported version range for inline scenes and files."""
    if not isinstance(scene, dict):
        raise ValueError('scene must be a JSON object')
    version = scene.get('schemaVersion', 6)
    if type(version) is not int or version < 1:
        raise ValueError('schemaVersion must be a positive integer')
    if version > CURRENT_SCHEMA_VERSION:
        raise ValueError(f'scene schema {version} is newer than supported schema {CURRENT_SCHEMA_VERSION}')


def migrate_scene(scene):
    """Return an independent, editable copy at the current schema version."""
    validate_version(scene)
    result = deepcopy(scene)
    # v0.8 introduces the version marker. Earlier scenes already use fields
    # understood by the current normalizer, so the migration is intentionally
    # data-preserving.
    result['schemaVersion'] = CURRENT_SCHEMA_VERSION
    return result


def load_scene(path):
    """Read and migrate a scene JSON file without changing the source file."""
    source = Path(path).expanduser().resolve()
    try:
        raw = json.loads(source.read_text(encoding='utf-8'))
    except json.JSONDecodeError as exc:
        raise ValueError(f'invalid scene JSON: {exc}') from exc
    return migrate_scene(raw), source

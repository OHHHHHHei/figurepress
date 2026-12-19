"""Shared boundary validation for the CLI and MCP entry points."""

from render import FORMATS


def normalize_formats(formats):
    """Validate and de-duplicate output formats while preserving caller order."""
    if formats is None:
        return None
    if not isinstance(formats, (list, tuple)) or not formats:
        raise ValueError('formats must be a nonempty list')
    unknown = [value for value in formats if value not in FORMATS]
    if unknown:
        raise ValueError('unknown formats: ' + ', '.join(map(str, unknown)))
    return list(dict.fromkeys(formats))


def validate_tool_arguments(tool, args):
    """Apply the common required and unknown-key checks used by every MCP call."""
    if not isinstance(args, dict):
        raise ValueError('arguments must be an object')
    properties = tool['inputSchema'].get('properties', {})
    unknown = args.keys() - properties.keys()
    if unknown:
        raise ValueError('unknown arguments: ' + ', '.join(sorted(unknown)))
    missing = set(tool['inputSchema'].get('required', ())) - args.keys()
    if missing:
        raise ValueError('missing required arguments: ' + ', '.join(sorted(missing)))
    return args

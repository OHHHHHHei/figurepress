"""Build local Codex, Antigravity, and Claude Code plugins from one source."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

if __package__:
    from .plugin_status import diagnose, missing_renderers
else:
    from plugin_status import diagnose, missing_renderers


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'plugin' / 'figurepress'
LOCAL = Path.home() / '.local' / 'share' / 'figurepress' / 'plugins'
PLUGIN = 'figurepress@figurepress-tools'


def _bootstrap(python, *, install=False):
    command = [str(python), str(SOURCE / 'cli.py'), 'bootstrap']
    if install:
        command.append('--install')
    return json.loads(subprocess.check_output(command, text=True))


def select_runtime(requested=None):
    """Use a working renderer without installing packages into the user's Python."""
    if requested is not None:
        status = _bootstrap(requested)
        if missing := missing_renderers(status):
            print(f"Selected Python lacks {', '.join(missing)}. Run --doctor for details.", file=sys.stderr)
        return requested

    executable = Path('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    private = LOCAL.parent / 'venv'
    candidates = (Path(sys.executable), ROOT / '.venv' / executable, private / executable)
    for candidate in dict.fromkeys(candidates):
        if candidate.is_file() and not missing_renderers(_bootstrap(candidate)):
            return candidate

    if sys.version_info < (3, 10):
        raise SystemExit('Automatic renderer setup requires Python 3.10+. Use --python for a custom runtime.')
    python = private / executable
    if not python.is_file():
        subprocess.run([sys.executable, '-m', 'venv', str(private)], check=True)
    status = _bootstrap(python, install=True)
    if status.get('error'):
        raise SystemExit(status['error'])
    if missing := missing_renderers(status):
        raise SystemExit(' '.join(status['missing'][name] for name in missing))
    return python


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def package(output, python):
    codex_manifest = json.loads((SOURCE / '.codex-plugin' / 'plugin.json').read_text(encoding='utf-8'))
    info = {key: codex_manifest[key] for key in ('name', 'version', 'description')}
    codex_marketplace = ROOT / '.agents' / 'plugins' / 'marketplace.json'
    shutil.copytree(codex_marketplace.parent, output / 'codex' / '.agents' / 'plugins', dirs_exist_ok=True)
    write_json(output / 'claude' / '.claude-plugin' / 'marketplace.json', {
        'name': 'figurepress-tools',
        'owner': {'name': 'FigurePress'},
        'plugins': [{'name': info['name'], 'source': './figurepress'}],
    })

    targets = (
        (output / 'codex' / 'plugin' / 'figurepress', '.codex-plugin/plugin.json',
         codex_manifest, '.mcp.json', './server.py'),
        (output / 'antigravity' / 'figurepress', 'plugin.json',
         {**info, 'displayName': 'FigurePress'}, 'mcp_config.json', '${PLUGIN_ROOT}/server.py'),
        (output / 'claude' / 'figurepress', '.claude-plugin/plugin.json',
         info, '.mcp.json', '${CLAUDE_PLUGIN_ROOT}/server.py'),
    )
    for root, manifest_file, manifest, mcp_file, server_script in targets:
        root.mkdir(parents=True, exist_ok=True)
        for module in SOURCE.glob('*.py'):
            shutil.copy2(module, root / module.name)
        shutil.copy2(SOURCE / 'gallery_palettes.json', root)
        shutil.copytree(SOURCE / 'skills', root / 'skills', dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('__pycache__', '.DS_Store'))
        write_json(root / manifest_file, manifest)
        server = {'command': str(python), 'args': [server_script]}
        if manifest_file.startswith('.codex-plugin/'):
            server['cwd'] = '.'
        write_json(root / mcp_file, {'mcpServers': {'figurepress': server}})
        print(f"{info['version']}  {root}", flush=True)


def list_json(*args):
    return json.loads(subprocess.check_output([*args, '--json'], text=True))


def install(output):
    # Reuse the original local Codex marketplace if the user registered it previously.
    codex = output / 'codex'
    markets = list_json('codex', 'plugin', 'marketplace', 'list')['marketplaces']
    current = next((Path(m['root']) for m in markets if m['name'] == 'figurepress-tools'), None)
    if current == Path.home() / '.codex' / 'marketplaces' / 'figurepress-local' and current != codex:
        shutil.copytree(codex, current, dirs_exist_ok=True)
    elif current != codex:
        subprocess.run(['codex', 'plugin', 'marketplace', 'add', str(codex)], check=True)
    subprocess.run(['codex', 'plugin', 'add', PLUGIN], check=True)

    claude = list_json('claude', 'plugin', 'list')
    if any(p['id'] == PLUGIN and p['scope'] == 'user' for p in claude):
        markets = list_json('claude', 'plugin', 'marketplace', 'list')
        market = next((m for m in markets if m['name'] == 'figurepress-tools'), None)
        if not market or market['source'] != 'directory' or Path(market['path']).resolve() != (output / 'claude').resolve():
            raise SystemExit('Claude Code uses a different marketplace. Select its local package directory as output.')
        subprocess.run(['claude', 'plugin', 'update', PLUGIN, '--scope', 'user'], check=True)
    else:
        subprocess.run(['claude', 'plugin', 'install', 'figurepress', '--marketplace', str(output / 'claude'),
                        '--scope', 'user'], check=True)

    agy = output / 'antigravity' / 'figurepress'
    existing = next((p for p in list_json('agy', 'plugin', 'list') if p['name'] == 'figurepress'), None)
    if existing:
        # Local Antigravity plugins are unpacked directories. Refresh without disabling the plugin.
        dest = Path(existing['path'])
        if dest.resolve() != agy.resolve():
            shutil.copytree(agy, dest, dirs_exist_ok=True)
    else:
        subprocess.run(['agy', 'plugin', 'install', str(agy)], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', nargs='?', default=LOCAL, type=Path, help='Directory for the three plugin packages')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('--doctor', action='store_true', help='Check installed skills, tools, versions and renderers')
    action.add_argument('--install', action='store_true', help='Prepare renderers and install all three plugins')
    parser.add_argument('--python', type=Path, help='Use this MCP Python without installing dependencies')
    args = parser.parse_args()
    if args.doctor:
        sys.exit(diagnose(SOURCE))
    # Retain virtual-environment executables that are symlinks.
    requested = args.python.expanduser().absolute() if args.python else None
    if requested and not requested.is_file():
        parser.error(f'Python executable not found: {requested}')
    python = select_runtime(requested) if args.install else (requested or Path(sys.executable))
    print(f'MCP Python · {python}', flush=True)
    output = args.output.expanduser().absolute()
    package(output, python)
    if args.install:
        install(output)

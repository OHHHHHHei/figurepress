"""Report local FigurePress packages and the tools their configured servers expose."""

import json
import os
from pathlib import Path
import subprocess
import sys


def _load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def missing_renderers(status):
    """Scene exports are checked separately from optional desktop applications."""
    return [name for name in ('scene_png', 'scene_pdf') if not status['capabilities'].get(name)]


def _codex():
    home = Path(os.getenv('CODEX_HOME', Path.home()/'.codex'))
    cache = home/'plugins/cache/figurepress-tools/figurepress'
    manifest = max(cache.glob('*/.codex-plugin/plugin.json'), key=lambda p: p.stat().st_mtime, default=None)
    if not manifest:
        raise ValueError('no cached plugin')
    return manifest.parents[1]


def _claude():
    home = Path(os.getenv('CLAUDE_CONFIG_DIR', Path.home()/'.claude'))
    installs = _load(home/'plugins/installed_plugins.json')['plugins'].get('figurepress@figurepress-tools', [])
    for plugin in installs:
        if plugin['scope'] == 'user':
            return Path(plugin['installPath'])
    raise ValueError('user plugin not installed')


def _probe(folder, command):
    requests = [dict(jsonrpc='2.0', id=i, method=method, params={})
                for i, method in enumerate(('initialize', 'tools/list'), 1)]
    requests.append(dict(jsonrpc='2.0', id=3, method='tools/call',
                         params=dict(name='figurepress_status', arguments={})))
    proc = subprocess.run(command, cwd=folder, input=''.join(json.dumps(r)+'\n' for r in requests),
                          text=True, capture_output=True, timeout=5, check=True)
    info, catalog, health = [json.loads(line) for line in proc.stdout.splitlines()]
    tools = {tool['name']: tool['inputSchema'] for tool in catalog['result']['tools']}
    status = None
    if 'result' in health and not health['result'].get('isError'):
        status = json.loads(health['result']['content'][0]['text'])
    return info['result']['serverInfo']['version'], tools, status


def diagnose(source):
    expected, schemas, _ = _probe(source, [sys.executable, 'server.py'])
    print(f'Source {expected} · {len(schemas)} MCP tools')
    clients = [('Codex cache', _codex, '.mcp.json'),
               ('Claude Code', _claude, '.mcp.json'),
               ('Antigravity', lambda: Path.home()/'.gemini/config/plugins/figurepress', 'mcp_config.json')]
    problems = 0
    for name, locate, manifest in clients:
        try:
            folder = locate()
            config = _load(folder/manifest)['mcpServers']['figurepress']
            args = [arg.replace('${PLUGIN_ROOT}', str(folder)).replace('${CLAUDE_PLUGIN_ROOT}', str(folder))
                    for arg in config['args']]
            version, tools, status = _probe(folder, [config['command'], *args])
            issues = []
            if not status:
                issues.append('runtime diagnostics unavailable')
            elif missing := missing_renderers(status):
                issues.append('missing renderers ' + ', '.join(missing))
            if version != expected:
                issues.append(f'expected {expected}')
            if not (folder/'skills/draw-research-figure/SKILL.md').is_file():
                issues.append('missing skill')
            changed = sorted(key for key in schemas if tools.get(key) != schemas[key])
            if changed:
                issues.append('missing or out-of-date tools ' + ', '.join(changed))
            state = ', '.join(issues) if issues else 'OK'
            print(f'{name} · {version} · {len(tools)} MCP tools · {state} · {folder}')
            if status:
                print(f"  {status['python']} · " + ', '.join(k for k, v in status['capabilities'].items() if v))
                for hint in status['missing'].values():
                    print(f'  {hint}')
            problems += bool(issues)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            print(f'{name} · unavailable · {exc}')
            problems += 1
    print('Active session unknown. Call figurepress_status in the client. Reconnect or restart for stale tools or Transport closed.')
    return int(bool(problems))

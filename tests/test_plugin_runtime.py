"""Runtime selection without touching the installed plugins or downloading packages."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import package_plugins as plugins


READY = {'capabilities': {'scene_png': True, 'scene_pdf': True}}
INCOMPLETE = {'capabilities': {'scene_png': True, 'scene_pdf': False}}


class PluginRuntimeTest(unittest.TestCase):
    def test_uses_ready_project_environment(self):
        with TemporaryDirectory() as folder, patch.object(plugins, 'ROOT', Path(folder)):
            path = plugins.ROOT / '.venv' / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
            path.parent.mkdir(parents=True)
            path.touch()
            with patch.object(plugins, '_bootstrap', side_effect=[INCOMPLETE, READY]):
                self.assertEqual(plugins.select_runtime(), path)

    def test_explicit_runtime_is_only_probed(self):
        requested = Path('custom/python')
        with patch.object(plugins, '_bootstrap', return_value=READY) as probe:
            self.assertEqual(plugins.select_runtime(requested), requested)
            probe.assert_called_once_with(requested)

    @unittest.skipIf(sys.version_info < (3, 10), 'renderer setup requires Python 3.10+')
    def test_provisioning_targets_only_private_environment(self):
        with TemporaryDirectory() as folder, patch.object(plugins, 'ROOT', Path(folder)), \
                patch.object(plugins, 'LOCAL', Path(folder) / 'plugins'), \
                patch.object(plugins.subprocess, 'run') as create, \
                patch.object(plugins, '_bootstrap', side_effect=[INCOMPLETE, READY]) as probe:
            python = plugins.select_runtime()
            self.assertEqual(python.parent.parent, Path(folder) / 'venv')
            create.assert_called_once_with([sys.executable, '-m', 'venv', str(python.parent.parent)], check=True)
            probe.assert_called_with(python, install=True)

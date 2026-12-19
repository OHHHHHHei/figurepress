"""Check and optionally install optional FigurePress render dependencies."""
import subprocess
import sys

from runtime_status import capabilities

PACKAGES = ('resvg==0.2.0', 'CairoSVG==2.9.1')


def bootstrap(install=False):
    """Report optional dependencies, or install the two Python render packages."""
    if type(install) is not bool:
        raise ValueError('install must be a boolean')
    available, missing = capabilities()
    result = {'python': sys.executable, 'installed': False,
              'capabilities': available, 'missing': missing, 'requested': []}
    if not install:
        return result
    result['requested'] = list(PACKAGES)
    if sys.version_info < (3, 10):
        result['error'] = 'Optional Python render dependencies require Python 3.10 or newer.'
        return result
    run = subprocess.run([sys.executable, '-m', 'pip', 'install', *PACKAGES],
                         capture_output=True, text=True)
    if run.returncode:
        result['error'] = (run.stderr or run.stdout).strip()[-1500:]
        return result
    available, missing = capabilities()
    result.update(installed=True, capabilities=available, missing=missing)
    return result

"""Packaged application smoke test. Writes a report without requiring a GUI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import os
import importlib
from importlib.metadata import version

import nexus_core as core


def main(args):
    report = {}
    try:
        report['keyring'] = version('keyring')
        if sys.platform == 'win32':
            importlib.import_module('keyring.backends.Windows')
        elif sys.platform.startswith('linux'):
            importlib.import_module('keyring.backends.SecretService')
        coords = core.ENGINES / 'CoordsFinder' / 'bin' / ('coordsfinder.exe' if os.name == 'nt' else 'coordsfinder')
        result = subprocess.run([str(coords), '--help'], capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError('CoordsFinder help failed')
        report['coordsfinder'] = 'ok'
        adapter = core.load_seed_adapter()
        with adapter.SeedMapperEngine() as engine:
            report['seedmapper'] = engine.biome_at(0, 64, 0)['biome']
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            pattern = path / 'pattern.txt'
            pattern.write_text('1100\\n1100\\n0011\\n0011\\n'.replace('\\n', '\n'), encoding='utf-8')
            worker = ([sys.executable, '--cloud-worker'] if core.FROZEN else
                      [sys.executable, str(core.ENGINES / 'CloudFinder' / 'cf.py')])
            result = subprocess.run([*worker, '--pattern-file', str(pattern),
                '--json-output', str(path / 'cloud.json'), '--spawn-range', '1000'], timeout=120)
            if result.returncode or not (path / 'cloud.json').is_file():
                raise RuntimeError('CloudFinder worker failed')
            report['cloudfinder'] = json.loads((path / 'cloud.json').read_text())['status']
        report['status'] = 'ok'
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
    if args:
        Path(args[0]).write_text(json.dumps(report, indent=2), encoding='utf-8')
    elif sys.stdout:
        print(json.dumps(report, indent=2))
    return int(report['status'] != 'ok')

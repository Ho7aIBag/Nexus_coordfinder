"""Copy a public release snapshot into an empty checkout. Never copies user data."""
import argparse
from pathlib import Path
import shutil
import subprocess

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('destination', type=Path)
dest = parser.parse_args().destination.resolve()
if dest == root or root in dest.parents:
    raise SystemExit('Choose a destination outside the source tree')
if not dest.is_dir() or any(p.name != '.git' for p in dest.iterdir()):
    raise SystemExit('Destination must be an empty directory or checkout')

fixed = [
    '.gitignore', '.gitattributes', 'README.md', 'LICENSE', 'requirements.txt', 'NEXUS.py', 'NEXUS.spec',
    'nexus_core.py', 'nexus_ui.py', 'nexus_vision.py', 'nexus_biomes.py',
    'nexus_selftest.py', 'nexus_credentials.py', '.github/workflows/release.yml',
    'engines/CloudFinder/cf.py', 'engines/CloudFinder/clouds.png',
    'engines/CloudFinder/LICENSE', 'engines/CloudFinder/README.md',
    'engines/CoordsFinder/Cargo.toml', 'engines/CoordsFinder/Cargo.lock',
    'engines/CoordsFinder/LICENSE', 'engines/CoordsFinder/README.md',
    'engines/SeedMapper/seedmapper_engine.py', 'engines/SeedMapper/native/CMakeLists.txt',
    'engines/SeedMapper/native/nexus_seedmapper.c',
]
files = {Path(p) for p in fixed}
for pattern in ('packaging/*.py', 'packaging/*.sh', 'packaging/*.nsi',
                'packaging/*.txt', 'packaging/*.md', 'tests/test_nexus*.py',
                'engines/CoordsFinder/src/**/*.rs', 'engines/CoordsFinder/src/**/*.wgsl',
                'engines/SeedMapper/tests/test_*.py'):
    files.update(p.relative_to(root) for p in root.glob(pattern) if p.is_file())
vendor = 'engines/SeedMapper/vendor/cubiomes'
tracked = subprocess.check_output(['git', 'ls-files', '-z', vendor], cwd=root).decode().split('\0')
for entry in tracked:
    p = Path(entry)
    if entry and '.github' not in p.parts and (
        p.suffix.lower() in ('.c', '.h', '.json', '.inc', '.txt') or p.name in ('LICENSE', 'COPYING')):
        files.add(p)
for relative in sorted(files):
    source = root / relative
    if not source.is_file() or source.is_symlink():
        raise SystemExit(f'Missing or unsafe source: {relative}')
    target = dest / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
print(f'Copied {len(files)} public source files to {dest}')

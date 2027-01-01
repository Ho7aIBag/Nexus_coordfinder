"""Stage only runtime resources and freshly built native engines."""
import argparse
from pathlib import Path
import shutil

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--coords', required=True, type=Path)
parser.add_argument('--seed', required=True, type=Path)
args = parser.parse_args()
bundle = root / 'bundle_resources'
if bundle.exists():
    shutil.rmtree(bundle)
files = [
    (args.coords, 'engines/CoordsFinder/bin/' + args.coords.name),
    (args.seed, 'engines/SeedMapper/bin/' + args.seed.name),
    (root / 'engines/CloudFinder/cf.py', 'engines/CloudFinder/cf.py'),
    (root / 'engines/CloudFinder/clouds.png', 'engines/CloudFinder/clouds.png'),
    (root / 'engines/SeedMapper/seedmapper_engine.py', 'engines/SeedMapper/seedmapper_engine.py'),
]
for source, relative in files:
    target = bundle / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)

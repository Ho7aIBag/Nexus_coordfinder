"""Create synthetic texture fixtures for CI. These are never packaged."""
from pathlib import Path
import argparse
import random
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from nexus_core import TOP_TEXTURES, SIDE_TEXTURES, REFERENCES

parser = argparse.ArgumentParser()
parser.add_argument('--force', action='store_true')
args = parser.parse_args()
REFERENCES.mkdir(parents=True, exist_ok=True)
for i, name in enumerate(sorted(set(TOP_TEXTURES.values()) | set(SIDE_TEXTURES.values()))):
    path = REFERENCES / (name + '.png')
    if path.exists() and not args.force:
        continue
    rng = random.Random(100 + i)
    small = Image.new('L', (8, 8))
    small.putdata([rng.randrange(95, 146) for _ in range(64)])
    image = small.resize((16, 16), Image.Resampling.NEAREST).convert('RGB')
    image.save(path)

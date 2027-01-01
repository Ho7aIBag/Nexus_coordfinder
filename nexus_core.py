"""Evidence validation and engine coordination for NEXUS. No Qt dependency."""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from itertools import combinations

from PIL import Image
import requests

ROOT = Path(__file__).resolve().parent
FROZEN = bool(getattr(sys, 'frozen', False))
if FROZEN:
    if os.name == 'nt':
        DATA_ROOT = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local')) / 'NEXUS'
    else:
        DATA_ROOT = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share')) / 'nexus'
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
else:
    DATA_ROOT = ROOT
ENGINES = ROOT / 'engines'
REFERENCES = DATA_ROOT / 'assets' / 'vanilla'
PROVIDERS = ('Gemini', 'Groq', 'OpenRouter')
TOP_TEXTURES = {
    'stone': 'stone', 'dirt': 'dirt', 'grass_block': 'grass_block_top',
    'sand': 'sand', 'red_sand': 'red_sand', 'deepslate': 'deepslate_top',
    'bedrock': 'bedrock', 'podzol': 'podzol_top', 'mycelium': 'mycelium_top',
    'rooted_dirt': 'rooted_dirt', 'dirt_path': 'dirt_path_top',
    'sculk': 'sculk', 'netherrack': 'netherrack',
}
SIDE_TEXTURES = {'stone': 'stone', 'deepslate': 'deepslate', 'bedrock': 'bedrock'}
# IDs and region sizes from the bundled Cubiomes finders.h / finders.c for 26.4.
STRUCTURES = {'village': (5, 34), 'desert_pyramid': (1, 32), 'jungle_temple': (2, 32),
              'swamp_hut': (3, 32), 'igloo': (4, 32), 'outpost': (10, 32)}
PROMPT = '''Analyze this Minecraft Java screenshot. Return JSON only with keys
image_kind (minecraft_view, application_ui, other, unknown), embedded_view_box
(null or [left,top,right,bottom] normalized to 0..1), scan_regions (array),
screen_grid_aligned (boolean),
perspective (top_down, oblique, first_person, unknown), grid_calibrated (boolean),
grid_evidence (string), blocks (array), clouds (null or object), biomes (array),
scene_summary (string), limitations (array), structures (array). Analyze unobstructed regions separately.
For blocks report only visible, identifiable top or side faces. Each item has x,y,z integer
relative to one visible origin block (0,0,0), block (Minecraft ID), corners (four
pixel [x,y] pairs), face (top or side), confidence (0..1),
region (string), evidence (string). Define +X and +Z along the two perpendicular
horizontal grid axes, consistently, with +Y upwards. Corner order must reflect
the same grid orientation across all top faces, in order local corner, +X, +X+Z,
+Z. For side faces use visible upper-left, upper-right, lower-right, lower-left.
Do not infer compass directions from
screen orientation. If grid adjacency or corner order cannot be established, set
grid_calibrated false and omit block coordinates. Do not guess texture rotations,
offsets, world coordinates, hidden faces or biome IDs. Describe visible texture
and state differences in evidence. For biomes report only supported biome IDs with
x,y,z relative to the same origin and confidence, evidence. Omit ambiguous biomes.
For scan_regions provide objects with block (ID), box [left,top,right,bottom]
normalized to 0..1, and confidence. These are hints for local pixel matching.
Set screen_grid_aligned true only for a straight-down view whose block edges
follow the horizontal and vertical image axes. An oblique view is not aligned.
If the image is a screenshot of a desktop application, browser or GUI containing
a Minecraft preview, set image_kind to application_ui. If a rectangular Minecraft
viewport is visible, give its exact bounding box in embedded_view_box, excluding
all application chrome and letterboxing. Omit measurements for the UI itself.
For clearly identifiable structures only, use type village, desert_pyramid,
jungle_temple, swamp_hut, igloo or outpost. Structure entries contain type,
x,z relative to the same origin, radius (location uncertainty in blocks), confidence,
and evidence. Omit structures when their location cannot be calibrated.
For clouds return null unless a rectangular cloud mask can actually be observed
from a calibrated overhead view. Otherwise provide rows of 1 (cloud), 0 (clear),
? (unknown), view (top or bottom), confidence and evidence. Set grid_aligned true
only if the mask has been rectified to the same local +X right, +Z down grid as
the block observations. Include grid_evidence describing that alignment. Otherwise
set grid_aligned false. Ignore HUD and overlays.
Do not fill missing observations with guesses.'''
PROMPT += '''
Keep responses compact. Return at most 24 block faces, 6 scan regions, 8 biome
observations and 4 structures. Use short evidence strings. Put image_kind,
perspective and grid flags before arrays. Return complete valid JSON.'''
PROMPT += '''
Also return biome_regions, an array of up to 8 visual biome hypotheses.
Each entry has id (a vanilla biome ID), box [left,top,right,bottom] normalized
to the image, confidence (0..1), and evidence describing visible terrain or
vegetation. These boxes are visual hypotheses, independent of grid calibration.
Only label biomes supported by distinctive features. Grass alone does not
establish plains and water alone does not establish river. Omit uncertain IDs.
Do not infer block coordinates or cloud masks from these boxes.'''

_cache = {}
_cache_lock = threading.Lock()


def parse_json(text):
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text.strip(), flags=re.I)
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end <= start:
        raise ValueError('Provider did not return a JSON object')
    doc = json.loads(text[start:end + 1])
    if not isinstance(doc, dict):
        raise ValueError('Provider response is not an object')
    return normalize_observations(doc)


def normalize_observations(doc):
    """Accept vanilla namespaced IDs emitted by vision models consistently."""
    result = dict(doc)
    for category, field in (('blocks', 'block'), ('scan_regions', 'block'),
                            ('biomes', 'id'), ('biome_regions', 'id'), ('structures', 'type')):
        rows = doc.get(category)
        if isinstance(rows, list):
            result[category] = [
                dict(row, **{field: row[field][10:]})
                if isinstance(row, dict) and isinstance(row.get(field), str)
                and row[field].startswith('minecraft:') else row
                for row in rows]
    return result


def post_vision(url, **kwargs):
    """Retry transient provider responses without exposing API credentials."""
    for attempt in range(3):
        response = requests.post(url, **kwargs)
        if response.status_code not in (429, 500, 502, 503, 504) or attempt == 2:
            return response
        try:
            delay = float(response.headers.get('Retry-After', 2 ** attempt))
        except (ValueError, TypeError):
            delay = 2 ** attempt
        time.sleep(max(0, min(delay, 10)))
    return response


def call_provider(name, image, cfg):
    key = str(cfg.get(name.lower() + '_api_key', '')).strip()
    model = str(cfg.get(name.lower() + '_model', '')).strip()
    if not key or not model:
        raise ValueError(f'{name} key or model missing')
    token = hashlib.sha256(image + json.dumps([name, model, key, PROMPT]).encode()).hexdigest()
    with _cache_lock:
        if token in _cache:
            return _cache[token]
    b64 = base64.b64encode(image).decode('ascii')
    timeout = (15, int(cfg.get('_vision_read_timeout', 180)))
    if name == 'Gemini':
        if not re.fullmatch(r'[A-Za-z0-9._-]+', model):
            raise ValueError('Invalid Gemini model ID')
        response = post_vision(
            f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
            headers={'x-goog-api-key': key}, timeout=timeout,
            json={'contents': [{'parts': [{'text': PROMPT}, {'inline_data': {
                'mime_type': 'image/png', 'data': b64}}]}],
                'generationConfig': {'temperature': 0.1, 'maxOutputTokens': 8192,
                                     'responseMimeType': 'application/json'}})
    else:
        url = {'Groq': 'https://api.groq.com/openai/v1/chat/completions',
               'OpenRouter': 'https://openrouter.ai/api/v1/chat/completions'}[name]
        limits = {'max_completion_tokens': 8192, 'response_format': {'type': 'json_object'}} if name == 'Groq' else {'max_tokens': 8192}
        response = post_vision(url, headers={'Authorization': 'Bearer ' + key},
            timeout=timeout, json={'model': model, 'temperature': 0.1, **limits,
            'messages': [{'role': 'user', 'content': [
                {'type': 'text', 'text': PROMPT}, {'type': 'image_url',
                'image_url': {'url': 'data:image/png;base64,' + b64}}]}]})
    if not response.ok:
        # Avoid recording credentials or provider response bodies in reports.
        raise RuntimeError(f'{name} HTTP {response.status_code}')
    body = response.json()
    if name == 'Gemini':
        text = ''.join(p.get('text', '') for p in body['candidates'][0]['content']['parts'])
    else:
        text = body['choices'][0]['message']['content']
    doc = parse_json(text)
    with _cache_lock:
        if len(_cache) >= 24:
            _cache.pop(next(iter(_cache)))
        _cache[token] = doc
    return doc


def configured_providers(cfg):
    enabled = cfg.get('provider_enabled', {})
    if not isinstance(enabled, dict):
        enabled = {}
    return [n for n in PROVIDERS if enabled.get(n, True) is True
            and str(cfg.get(n.lower() + '_api_key', '')).strip()
            and str(cfg.get(n.lower() + '_model', '')).strip()]


def analyze_providers(image, cfg, notify=lambda _: None):
    names = configured_providers(cfg)
    if not names:
        raise ValueError('Configure at least one vision provider')
    results, errors = {}, {}
    notify('Analyzing screenshot with configured providers')
    for name in names:
        notify('Vision ' + name + ': analyzing')
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        futures = {pool.submit(call_provider, n, image, cfg): n for n in names}
        for future in as_completed(futures):
            name = futures[future]
            try:
                results[name] = future.result()
                notify('Vision ' + name + ': completed')
            except Exception as exc:
                errors[name] = type(exc).__name__ + ': ' + str(exc)[:180]
                notify('Vision ' + name + ': failed; using available providers')
    if not results:
        raise RuntimeError('All vision providers failed: ' + json.dumps(errors))
    return results, errors


def number(value, lo, hi):
    return type(value) in (int, float) and math.isfinite(value) and lo <= value <= hi


def position(row):
    vals = tuple(row.get(k) for k in ('x', 'y', 'z'))
    return vals if all(type(v) is int and -127 <= v <= 127 for v in vals) else None


def match_texture(image, row, reference_dir=REFERENCES):
    """Measure a rectified top face against a supplied canonical texture PNG."""
    block = row.get('block')
    face = row.get('face', 'top')
    textures = TOP_TEXTURES if face == 'top' else SIDE_TEXTURES if face == 'side' else {}
    if not isinstance(block, str) or block not in textures:
        return None
    path = reference_dir / (textures[block] + '.png')
    if not path.is_file():
        return None
    corners = row.get('corners')
    if not isinstance(corners, list) or len(corners) != 4 or any(
        not isinstance(p, list) or len(p) != 2 or not all(number(v, 0, 100000) for v in p)
        for p in corners):
        return None
    if any(x >= image.width or y >= image.height for x, y in corners):
        return None
    # PIL QUAD expects TL, BL, BR, TR. Reject degenerate or nonconvex faces.
    points = [tuple(p) for p in corners]
    cross = []
    for i in range(4):
        a, b, c = (points[(i + j) % 4] for j in range(3))
        cross.append((b[0]-a[0])*(c[1]-b[1]) - (b[1]-a[1])*(c[0]-b[0]))
    if not (all(v > 3 for v in cross) or all(v < -3 for v in cross)):
        return None
    plane = grid_projection(corners)
    if not plane:
        return None
    a, b, c, d, e, f, g, h = plane.coefficients
    crop = image.transform((16, 16), Image.Transform.PERSPECTIVE,
        (a/16, b/16, c, d/16, e/16, f, g/16, h/16), Image.Resampling.BILINEAR)
    with Image.open(path) as ref:
        ref = ref.convert('RGB').resize((16, 16), Image.Resampling.BILINEAR)
    def signal(im):
        values = list(im.convert('L').tobytes())
        mean = sum(values) / len(values)
        centered = [v - mean for v in values]
        norm = math.sqrt(sum(v*v for v in centered))
        return [v/norm for v in centered] if norm > 15 else None
    sample = signal(crop)
    if not sample:
        return None
    scores = []
    for turns in range(4):
        rotated = ref.rotate(-90 * turns)
        s = signal(rotated)
        scores.append(sum(a*b for a, b in zip(sample, s)) if s else -1)
    if face == 'side':
        scores = [max(scores[0], scores[2]), max(scores[1], scores[3])]
    order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    if scores[order[0]] < 0.78 or scores[order[0]] - scores[order[1]] < 0.10:
        return None
    return {'variant': order[0], 'correlation': round(scores[order[0]], 4)}


def valid_row(row):
    return isinstance(row, dict) and number(row.get('confidence'), 0, 1) and bool(
        isinstance(row.get('evidence'), str) and row['evidence'].strip())


def grid_projection(corners):
    """Fit a planar projective transform from the visible origin top face."""
    if not (isinstance(corners, list) and len(corners) == 4 and all(
            isinstance(p, list) and len(p) == 2 and all(number(v, 0, 100000) for v in p)
            for p in corners)):
        return None
    area = sum(corners[i][0]*corners[(i+1)%4][1] - corners[(i+1)%4][0]*corners[i][1]
               for i in range(4))
    if area <= 0:  # Mirrored grids cannot be represented by scanner yaw rotations.
        return None
    equations = []
    for (x, z), (u, v) in zip(((0, 0), (1, 0), (1, 1), (0, 1)), corners):
        equations.extend([[x, z, 1, 0, 0, 0, -u*x, -u*z, u],
                          [0, 0, 0, x, z, 1, -v*x, -v*z, v]])
    for col in range(8):
        pivot = max(range(col, 8), key=lambda i: abs(equations[i][col]))
        if abs(equations[pivot][col]) < 1e-8:
            return None
        equations[col], equations[pivot] = equations[pivot], equations[col]
        divisor = equations[col][col]
        equations[col] = [n / divisor for n in equations[col]]
        for i in range(8):
            if i != col:
                factor = equations[i][col]
                equations[i] = [a - factor*b for a, b in zip(equations[i], equations[col])]
    a, b, c, d, e, f, g, h = [row[8] for row in equations]
    def project(x, z, y=0):
        denom = g*x + h*z + 1
        if abs(denom) < 1e-6:
            return None
        return ((a*x + b*z + c)/denom, (d*x + e*z + f)/denom)
    project.coefficients = (a, b, c, d, e, f, g, h)
    return project


def vertical_projection(plane, side):
    """Use a visible origin side to calibrate vertical displacement."""
    if not plane or not isinstance(side, list) or len(side) != 4 or not all(
            isinstance(p, list) and len(p) == 2 and all(number(v, 0, 100000) for v in p) for p in side):
        return None
    square = [(0, 0), (1, 0), (1, 1), (0, 1)]
    edges = []
    for i in range(4):
        for p, q in ((square[i], square[(i+1)%4]), (square[(i+1)%4], square[i])):
            edges.append((math.dist(plane(*p), side[0]) + math.dist(plane(*q), side[1]), p, q))
    error, p, q = min(edges)
    width = math.dist(side[0], side[1])
    if error > max(8, width * .30):
        return None
    a, b, c, d, e, f, g, h = plane.coefficients
    equations = []
    for (x, z), (u, v) in zip((p, q), side[3:1:-1]):
        den = g*x + h*z + 1
        equations.extend([[-1, 0, u, u*den - (a*x+b*z+c)],
                          [0, -1, v, v*den - (d*x+e*z+f)]])
    # Solve the overdetermined system using normal equations.
    normal = [[sum(r[i]*r[j] for r in equations) for j in range(3)] +
              [sum(r[i]*r[3] for r in equations)] for i in range(3)]
    for col in range(3):
        pivot = max(range(col, 3), key=lambda i: abs(normal[i][col]))
        if abs(normal[pivot][col]) < 1e-7:
            return None
        normal[col], normal[pivot] = normal[pivot], normal[col]
        div = normal[col][col]
        normal[col] = [v/div for v in normal[col]]
        for i in range(3):
            if i != col:
                mul = normal[i][col]
                normal[i] = [v-mul*w for v, w in zip(normal[i], normal[col])]
    iy, jy, ky = [r[3] for r in normal]
    def project(x, z, y=0):
        den = g*x + h*z + ky*y + 1
        if abs(den) < 1e-6:
            return None
        return ((a*x+b*z+c+iy*y)/den, (d*x+e*z+f+jy*y)/den)
    if any(project(x, z, -1) is None or math.dist(project(x, z, -1), s) > max(4, width*.15)
           for (x, z), s in zip((p, q), side[3:1:-1])):
        return None
    return project


def geometry_matches(row, project):
    pos, corners = position(row), row.get('corners')
    if not pos or not project or not isinstance(corners, list) or len(corners) != 4:
        return False
    if pos[1] != 0 and not getattr(project, 'vertical', False):
        return False
    if not all(isinstance(p, list) and len(p) == 2 and all(number(v, 0, 100000) for v in p)
               for p in corners):
        return False
    x, y, z = pos
    predicted = [project(x+dx, z+dz, y) for dx, dz in ((0, 0), (1, 0), (1, 1), (0, 1))]
    if any(p is None for p in predicted):
        return False
    edges = [math.dist(predicted[i], predicted[(i+1) % 4]) for i in range(4)]
    tolerance = max(4, min(edges) * .20)
    if row.get('face', 'top') == 'top':
        return all(math.dist(a, b) <= tolerance for a, b in zip(predicted, corners))
    # The upper edge of a side face must meet an edge of the projected top.
    return any(min(math.dist(corners[0], predicted[i]) + math.dist(corners[1], predicted[(i+1) % 4]),
                   math.dist(corners[1], predicted[i]) + math.dist(corners[0], predicted[(i+1) % 4]))
               <= 2*tolerance for i in range(4))


def validate_evidence(results, image_bytes, reference_dir=REFERENCES):
    """Require a consistent visible grid; measure rotations against local references."""
    image = Image.open(BytesIO(image_bytes)).convert('RGB')
    blocks, biomes, structures, clouds, rejected = {}, {}, {}, {}, []
    anchors = {}
    for provider, doc in results.items():
        calibrated = doc.get('grid_calibrated') is True and bool(doc.get('grid_evidence'))
        rows = doc.get('blocks', [])
        anchor = next((r.get('corners') for r in rows if valid_row(r) and r['confidence'] >= .75
                       and position(r) == (0, 0, 0) and r.get('face', 'top') == 'top'
                       and match_texture(image, r, reference_dir)), None) if isinstance(rows, list) else None
        project = grid_projection(anchor) if calibrated else None
        if project:
            anchors[provider] = anchor
        side = next((r.get('corners') for r in rows if isinstance(r, dict)
                     and position(r) == (0, 0, 0) and r.get('face') == 'side'
                     and valid_row(r) and r['confidence'] >= .75
                     and match_texture(image, r, reference_dir)), None) if isinstance(rows, list) else None
        vertical = vertical_projection(project, side)
        if vertical:
            vertical.vertical = True
            project = vertical
        for row in doc.get('blocks', []) if isinstance(doc.get('blocks'), list) else []:
            if not calibrated or not valid_row(row) or row['confidence'] < .75:
                continue
            if not geometry_matches(row, project):
                rejected.append({'provider': provider, 'reason': 'Grid geometry or vertical position unverified'})
                continue
            pos = position(row)
            measured = match_texture(image, row, reference_dir) if pos else None
            if not measured:
                rejected.append({'provider': provider, 'reason': 'No reliable local texture match',
                                 'position': pos, 'block': row.get('block')})
                continue
            key = (pos, row['block'], measured['variant'], row.get('face', 'top'))
            blocks.setdefault(key, {})[provider] = dict(row, **measured)
        for category, target in (('biomes', biomes), ('structures', structures)):
            rows = doc.get(category, [])
            for row in rows if isinstance(rows, list) else []:
                if not calibrated or not valid_row(row) or row['confidence'] < .82:
                    continue
                if category == 'biomes':
                    pos = position(row)
                    name = row.get('id')
                    if not pos or not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_]{1,60}', name):
                        continue
                    key = (pos, name)
                else:
                    if not isinstance(row.get('type'), str) or row['type'] not in STRUCTURES or not all(type(row.get(k)) is int and
                            -127 <= row[k] <= 127 for k in ('x', 'z')):
                        continue
                    if not number(row.get('radius'), 1, 128):
                        continue
                    key = (row['x'], row['z'], int(row['radius']), row['type'])
                target.setdefault(key, {})[provider] = row
        cp = doc.get('clouds')
        if valid_row(cp) and cp['confidence'] >= .82 and cp.get('view') in ('top', 'bottom'):
            rows = cp.get('rows')
            if (isinstance(rows, list) and 2 <= len(rows) <= 32 and
                all(isinstance(r, str) and 2 <= len(r) <= 32 and set(r) <= set('01?') for r in rows)
                and len({len(r) for r in rows}) == 1
                and sum(r.count('1') for r in rows) >= 3 and sum(r.count('0') for r in rows) >= 3):
                clouds.setdefault((tuple(rows), cp['view']), {})[provider] = cp

    # Select a shared visible origin. Providers with unusable grids do not block
    # fallback, while conflicting calibrated grids still require agreement.
    names = list(anchors)
    clusters = []
    for size in range(len(names), 0, -1):
        clusters = [set(group) for group in combinations(names, size) if all(
            all(math.dist(a, b) <= 5 for a, b in zip(anchors[left], anchors[right]))
            for left, right in combinations(group, 2))]
        if clusters:
            break
    selected = clusters[0] if len(clusters) == 1 and (len(clusters[0]) >= 2 or len(names) == 1) else set()
    shared_grid = bool(selected)
    for name in results.keys() - selected:
        rejected.append({'provider': name, 'reason': 'No shared calibrated grid'})
    # Conflicting labels at one grid position are excluded, even with multiple providers.
    by_position = {}
    for key, votes in blocks.items():
        votes = {n: row for n, row in votes.items() if n in selected}
        if votes:
            by_position.setdefault((key[0], key[3]), []).append((key, votes))
    accepted = []
    for (pos, face), options in by_position.items():
        if len(options) != 1:
            rejected.append({'position': pos, 'reason': 'Conflicting block observations'})
            continue
        (key, votes), = options
        accepted.append({'x': pos[0], 'y': pos[1], 'z': pos[2], 'block': key[1],
                         'variant': key[2], 'face': face, 'providers': list(votes),
                         'correlation': min(v['correlation'] for v in votes.values())})
    def agreed(items, cloud=False):
        output = []
        for key, votes in items.items():
            votes = votes if cloud else {n: row for n, row in votes.items() if n in selected}
            if len(votes) >= (2 if cloud else min(2, len(selected)) or 1):
                output.append((key, votes))
        return output
    exact_clouds = agreed(clouds, cloud=True)
    cloud_masks = [{'rows': list(k[0]), 'view': k[1], 'providers': list(v),
                    'grid_aligned': shared_grid and set(v) <= selected and all(
                        r.get('grid_aligned') is True and bool(r.get('grid_evidence')) for r in v.values())}
                   for k, v in exact_clouds] if len(exact_clouds) == 1 else []
    if not exact_clouds and shared_grid:
        # Providers can disagree on individual cells of the same calibrated mask.
        # Preserve only unanimous cells, retaining uncertainty elsewhere.
        shapes = {}
        for (rows, view), votes in clouds.items():
            for name, row in votes.items():
                if name in selected and row.get('grid_aligned') is True and row.get('grid_evidence'):
                    shapes.setdefault((view, len(rows), len(rows[0])), {})[name] = rows
        candidates = []
        for (view, height, width), votes in shapes.items():
            if len(votes) < 2:
                continue
            rows = [''.join(next(iter(values)) if len(values) == 1 else '?'
                    for values in ({mask[y][x] for mask in votes.values()} for x in range(width)))
                    for y in range(height)]
            if sum(r.count('1') for r in rows) >= 3 and sum(r.count('0') for r in rows) >= 3:
                candidates.append(dict(rows=rows, view=view, providers=sorted(votes), grid_aligned=True))
        if len(candidates) == 1:
            cloud_masks = candidates
    origins = [anchors[n] for n in names if n in selected]
    if not shared_grid:
        accepted, biomes, structures = [], {}, {}
        rejected.append({'reason': 'Providers lack a shared calibrated origin'})
    else:
        accepted = [r for r in accepted if len(r['providers']) >= min(2, len(selected))]
    positions = {(r['x'], r['y'], r['z']) for r in accepted}
    return {'origin_corners': origins[0] if shared_grid else None,
        'textures': accepted, 'biomes': [
        {'position': key[0], 'id': key[1], 'providers': list(v), 'status': 'inferred'}
        for key, v in agreed(biomes) if key[0] in positions],
        'structures': [{'x': k[0], 'z': k[1], 'radius': k[2], 'type': k[3],
                        'providers': list(v)} for k, v in agreed(structures)],
        'clouds': cloud_masks,
        'rejected': rejected, 'block_disagreements': sum(len(v) > 1 for v in by_position.values())}


def calibrated_offsets(calibration, image, evidence):
    """Accept measured seed nibbles tied to this screenshot."""
    if not isinstance(calibration, dict) or not calibration.get('source'):
        raise ValueError('Calibration requires measurement provenance')
    if calibration.get('image_sha256') != hashlib.sha256(image).hexdigest():
        raise ValueError('Calibration does not match the loaded screenshot')
    origin = calibration.get('origin_corners')
    observed = evidence.get('origin_corners')
    if not (isinstance(origin, list) and isinstance(observed, list) and len(origin) == len(observed) == 4
            and all(isinstance(p, list) and len(p) == 2 and all(number(v, 0, 100000) for v in p)
                    for p in origin) and all(math.dist(a, b) <= 5 for a, b in zip(origin, observed))):
        raise ValueError('Calibration origin does not match the observed grid origin')
    rows = calibration.get('offsets', [])
    if not isinstance(rows, list) or len(rows) > 256:
        raise ValueError('Invalid calibrated offset list')
    result = []
    for row in rows:
        if not isinstance(row, dict) or not position(row) or not row.get('measurement'):
            raise ValueError('Offset needs a grid position and measurement provenance')
        n = row.get('nibbles')
        if not isinstance(n, list) or len(n) != 3 or not any(v is not None for v in n) or not all(
                v is None or type(v) is int and 0 <= v <= 15 for v in n):
            raise ValueError('Offset nibbles must be 0–15 or null')
        result.append(dict(row, nibbles=n))
    return result


def calibrated_cloud_mask(calibration):
    mask = calibration.get('cloud_mask')
    if not isinstance(mask, dict) or not mask.get('measurement') or mask.get('view') not in ('top', 'bottom'):
        return None
    rows = mask.get('rows')
    if (not isinstance(rows, list) or not 2 <= len(rows) <= 32 or
        not all(isinstance(r, str) and 2 <= len(r) <= 32 and set(r) <= set('01?') for r in rows)
        or len({len(r) for r in rows}) != 1 or sum(r.count('1') for r in rows) < 3
        or sum(r.count('0') for r in rows) < 3):
        raise ValueError('Invalid measured cloud mask')
    return dict(rows=rows, view=mask['view'], providers=['user measurement'])


def make_config(evidence, cfg):
    textures = evidence['textures']
    offsets = evidence.get('offsets', []) if cfg.get('backend', 'gpu') == 'cpu' else []
    if not textures and not offsets:
        raise ValueError('No verified block texture filters or measured offsets are available.')
    if len(textures) > 256:
        raise ValueError('CoordsFinder supports at most 256 texture filters')
    lines = ['algorithm = Vanilla-3', 'scanOrder = spiral', 'directions = [0, 90, 180, 270]']
    for axis in 'xyz':
        lo, hi = cfg[axis + '_min'], cfg[axis + '_max']
        if type(lo) is not int or type(hi) is not int or not -2147483648 <= lo < hi <= 2147483647:
            raise ValueError('Invalid ' + axis.upper() + ' bounds')
        lines.append(f'{axis}Range = ({lo}, {hi})')
    tile = cfg.get('gpu_tile', 2048)
    if type(tile) is not int or not 16 <= tile <= 8192:
        raise ValueError('GPU tile size must be 16–8192')
    lines += ['errorTolerance = 0', 'cpuTileSize = (1024, 1024)',
              f'gpuTileSize = ({tile}, {tile})', 'verbose = false']
    if textures:
        lines.extend(['', '[filter]'])
    for r in textures:
        if not position(r) or type(r.get('variant')) is not int or r['variant'] not in range(4):
            raise ValueError('Invalid texture filter')
        if r.get('face') == 'side':
            if r['variant'] not in range(2) or r.get('block') not in SIDE_TEXTURES:
                raise ValueError('Invalid side texture filter')
            face = ' side'
        else:
            face = ' netherrack-up' if r.get('block') == 'netherrack' else ''
        lines.append(f"{r['x']} {r['y']} {r['z']} | {r['variant']}{face}")
    if offsets:
        lines.extend(['', '[offsets]'])
        for r in offsets:
            n = ' '.join('*' if v is None else str(v) for v in r['nibbles'])
            suffix = ' dripstone' if r.get('dripstone') is True else ''
            lines.append(f"{r['x']} {r['y']} {r['z']} | {n}{suffix}")
    return '\n'.join(lines) + '\n'


MATCH = re.compile(r'Found with (\d+) mismatch\(es\)! \((-?\d+),\s*(-?\d+|\?),\s*(-?\d+)\), direction (\d+)')

def parse_matches(path, cfg, limit=5000, unknown_y=False):
    found, seen, truncated = [], set(), False
    if not path.exists():
        return found, False
    with path.open(encoding='utf-8', errors='replace') as stream:
        for line in stream:
            m = MATCH.search(line)
            if not m:
                continue
            errors, x, y, z, direction = m.groups()
            # Offset-only builds can print 0 as an internal Y sentinel.
            x, y, z, direction = int(x), None if unknown_y or y == '?' else int(y), int(z), int(direction)
            if (direction not in (0, 90, 180, 270) or not cfg['x_min'] <= x < cfg['x_max']
                or not cfg['z_min'] <= z < cfg['z_max'] or
                (y is not None and not cfg['y_min'] <= y < cfg['y_max'])):
                continue
            key = (x, y, z, direction)
            if key in seen:
                continue
            if len(found) >= limit:
                truncated = True
                break
            seen.add(key)
            found.append(dict(x=x, y=y, z=z, direction=direction, mismatches=int(errors)))
    return found, truncated


def run_process(args, cwd, log_path, timeout, notify):
    """Run only caller-selected executables, draining both streams while monitoring."""
    events = queue.Queue(maxsize=1024)
    stopping = threading.Event()
    proc = subprocess.Popen(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding='utf-8', errors='replace', shell=False,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    def emit(event):
        while not stopping.is_set():
            try:
                events.put(event, timeout=.2)
                return
            except queue.Full:
                continue
    def read(stream, label):
        try:
            for line in stream:
                if stopping.is_set():
                    break
                emit((label, line))
        finally:
            stream.close()
            emit((label, None))
    threads = [threading.Thread(target=read, args=(stream, label), daemon=True)
               for stream, label in ((proc.stdout, 'stdout'), (proc.stderr, 'stderr'))]
    for thread in threads:
        thread.start()
    start, closed, tail = time.monotonic(), 0, []
    try:
        with log_path.open('w', encoding='utf-8') as log:
            while closed < 2:
                if time.monotonic() - start > timeout:
                    raise TimeoutError(f'Engine exceeded {timeout}s; log: {log_path}')
                try:
                    label, line = events.get(timeout=.25)
                except queue.Empty:
                    continue
                if line is None:
                    closed += 1
                    continue
                log.write(f'[{label}] {line}')
                log.flush()
                if log.tell() > 128 * 1024 * 1024:
                    raise RuntimeError(f'Engine log exceeded 128 MiB; scan stopped. See {log_path}')
                tail.append(line.rstrip())
                tail = tail[-60:]
                if 'Progress:' in line or 'Backend:' in line:
                    notify(line.strip())
        code = proc.wait(timeout=5)
        return code, '\n'.join(tail)
    finally:
        stopping.set()
        if proc.poll() is None:
            proc.kill()
            proc.wait()


class ScanFailure(RuntimeError):
    """The engine failed during a validated scan."""


def run_coords(evidence, cfg, run_dir, notify=lambda _: None):
    exe = ENGINES / 'CoordsFinder' / 'bin' / ('coordsfinder.exe' if os.name == 'nt' else 'coordsfinder')
    if not exe.is_file():
        raise RuntimeError('CoordsFinder executable missing')
    config = run_dir / 'search.conf'
    config.write_text(make_config(evidence, cfg), encoding='utf-8')
    backend = cfg.get('backend', 'gpu')
    if backend not in ('gpu', 'cpu'):
        raise ValueError('Unsupported backend')
    fingerprint = hashlib.sha256(exe.read_bytes()).hexdigest()
    cache_key = hashlib.sha256(json.dumps([1, fingerprint, config.read_text(encoding='utf-8'),
                                            backend, cfg['threads']], sort_keys=True).encode()).hexdigest()
    cache_dir = DATA_ROOT / 'projects' / 'scan_cache'
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / (cache_key + '.json')
    if cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding='utf-8'))
            rows = cached.get('matches')
            valid = isinstance(rows, list) and len(rows) <= 5000 and all(
                isinstance(r, dict) and type(r.get('x')) is int and type(r.get('z')) is int
                and cfg['x_min'] <= r['x'] < cfg['x_max'] and cfg['z_min'] <= r['z'] < cfg['z_max']
                and (r.get('y') is None or type(r['y']) is int and cfg['y_min'] <= r['y'] < cfg['y_max'])
                and r.get('direction') in (0, 90, 180, 270) and r.get('mismatches') == 0 for r in rows)
            if valid and cached.get('backend') == backend and Path(cached['log']).is_file():
                notify('Reusing completed CoordsFinder scan')
                return dict(cached, cached=True)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    code, detail = run_process([str(exe), '--backend', backend, '--validate', str(config)],
                               ROOT, run_dir / 'validate.log', 120, notify)
    if code:
        raise RuntimeError('CoordsFinder validation failed: ' + detail)
    output = run_dir / 'matches.txt'
    code, detail = run_process([str(exe), '--backend', backend, '--threads', str(cfg['threads']),
                               '--output', str(output), str(config)], ROOT,
                              run_dir / 'coordsfinder.log', cfg.get('scan_timeout', 3600), notify)
    if code:
        raise ScanFailure(f'CoordsFinder {backend} failed ({code}). See {run_dir}: ' + detail)
    if not output.is_file():
        raise RuntimeError('CoordsFinder completed without its requested match file')
    matches, truncated = parse_matches(output, cfg, unknown_y=not evidence['textures'])
    result = {'status': 'completed', 'matches': matches, 'truncated': truncated,
              'backend': backend, 'log': str(run_dir / 'coordsfinder.log'), 'cached': False}
    if not truncated:
        try:
            cache_file.write_text(json.dumps(result), encoding='utf-8')
        except OSError:
            pass
    return result


def run_coords_automatic(evidence, cfg, run_dir, notify=lambda _: None):
    """Select a supported backend and report any fallback explicitly."""
    mode = cfg.get('backend', 'auto')
    if mode != 'auto':
        return run_coords(evidence, cfg, run_dir, notify), []
    # The bundled GPU backend cannot process block offsets.
    backend = 'cpu' if evidence.get('offsets') else 'gpu'
    notify(f'Engine CoordsFinder: starting {backend.upper()}')
    try:
        return run_coords(evidence, dict(cfg, backend=backend), run_dir, notify), []
    except (ScanFailure, TimeoutError) as exc:
        if backend != 'gpu':
            raise
        note = f'GPU scan failed. Retrying on CPU. {exc}'
        notify('Engine CoordsFinder: GPU failed, retrying on CPU')
        # Preserve GPU diagnostics when the CPU retry writes its own logs.
        retry_dir = run_dir / 'cpu_retry'
        retry_dir.mkdir(exist_ok=True)
        try:
            return run_coords(evidence, dict(cfg, backend='cpu'), retry_dir, notify), [note]
        except Exception as retry_error:
            raise ScanFailure(f'{note}\nCPU retry failed: {retry_error}') from retry_error


def run_cloud(clouds, spawn_range, run_dir):
    if not clouds:
        return {'status': 'skipped: no agreed usable cloud mask'}
    inp, out = run_dir / 'cloud_pattern.txt', run_dir / 'cloud_output.json'
    inp.write_text('\n'.join(clouds[0]['rows']) + '\n', encoding='utf-8')
    cli = ENGINES / 'CloudFinder' / 'cf.py'
    worker = [sys.executable, '--cloud-worker'] if FROZEN else [sys.executable, str(cli)]
    code, detail = run_process([*worker, '--pattern-file', str(inp),
        '--json-output', str(out), '--view', clouds[0]['view'], '--spawn-range', str(int(spawn_range))],
        ROOT, run_dir / 'cloud.log', 120, lambda _: None)
    if code or not out.is_file():
        return {'status': 'error', 'detail': detail}
    result = json.loads(out.read_text(encoding='utf-8'))
    result['grid_aligned'] = clouds[0].get('grid_aligned') is True
    return result


def rotate(x, z, direction):
    return {0: (x, z), 90: (-z, x), 180: (-x, -z), 270: (z, -x)}[direction]


def load_seed_adapter():
    path = ENGINES / 'SeedMapper' / 'seedmapper_engine.py'
    spec = importlib.util.spec_from_file_location('nexus_seed_adapter', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def biome_key(name):
    return re.sub(r'[^a-z0-9]', '', str(name).lower().removeprefix('minecraft:'))


def structure_context(engine, x, z, cache, kind='village'):
    structure_id, chunks = STRUCTURES[kind]
    width = chunks * 16
    rx, rz = x // width, z // width
    attempts = []
    for a in range(rx - 1, rx + 2):
        for b in range(rz - 1, rz + 2):
            key = (kind, a, b)
            if key not in cache:
                p = engine.structure_attempt(structure_id, a, b)
                if p:
                    p['biome_viable'] = engine.structure_biome_viable(structure_id, p['x'], p['z'])
                cache[key] = p
            p = cache[key]
            if p:
                attempts.append(dict(p, distance=round(math.hypot(p['x']-x, p['z']-z), 1)))
    return sorted(attempts, key=lambda p: p['distance'])


def analyze_seed(matches, evidence, seed, notify=lambda _: None):
    if seed is None or str(seed).strip() == '':
        return {'status': 'skipped: configure your world seed', 'results': []}
    try:
        adapter = load_seed_adapter()
        rows, sample_cache, structure_cache = [], {}, {}
        with adapter.SeedMapperEngine(seed=int(seed)) as engine:
            for i, candidate in enumerate(matches):
                if i % 100 == 0:
                    notify(f'SeedMapper: {i}/{len(matches)} candidates')
                row = dict(candidate)
                x, y, z, direction = (row[k] for k in ('x', 'y', 'z', 'direction'))
                samples, agreements, conflicts = [], 0, 0
                for obs in evidence['biomes']:
                    dx, dy, dz = obs['position']
                    if y is None:
                        continue
                    dx, dz = rotate(dx, dz, direction)
                    key = (x + dx, y + dy, z + dz)
                    if key not in sample_cache:
                        sample_cache[key] = engine.biome_at(*key)
                    sample = sample_cache[key]
                    match = biome_key(sample['biome']) == biome_key(obs['id'])
                    agreements += int(match)
                    conflicts += int(not match)
                    samples.append({'sample': sample, 'observed': obs['id'], 'compatible': match})
                nearby = structure_context(engine, x, z, structure_cache)
                contexts = {'village': nearby}
                for kind in {obs['type'] for obs in evidence['structures']} - {'village'}:
                    contexts[kind] = structure_context(engine, x, z, structure_cache, kind)
                structure_support = 0
                for obs in evidence['structures']:
                    dx, dz = rotate(obs['x'], obs['z'], direction)
                    if any(p['biome_viable'] and math.hypot(p['x']-(x+dx), p['z']-(z+dz))
                           <= obs['radius'] for p in contexts[obs['type']]):
                        structure_support += 1
                distribution = []
                if y is not None:
                    for dx, dz in ((0, 0), (32, 0), (-32, 0), (0, 32), (0, -32)):
                        key = (x + dx, y, z + dz)
                        if key not in sample_cache:
                            sample_cache[key] = engine.biome_at(*key)
                        distribution.append(sample_cache[key])
                row.update(biome_samples=samples, biome_agreements=agreements,
                           biome_conflicts=conflicts, nearby_biome_samples=distribution,
                           structure_attempts=contexts,
                           structure_support=structure_support)
                rows.append(row)
            version = engine.backend_version
        return {'status': 'completed', 'backend_version': version, 'results': rows}
    except Exception as exc:
        return {'status': 'unavailable', 'detail': str(exc), 'results': []}


def explore_seed_biomes(results, cfg, notify=lambda _: None, allow_single=False):
    from nexus_biomes import inferred_pairs, search_boundaries
    pairs = inferred_pairs(results, allow_single=allow_single)
    if not pairs:
        return {'status': 'skipped: no corroborated biome boundaries', 'results': [], 'leads': []}
    if cfg.get('seed') is None or str(cfg.get('seed')).strip() == '':
        return {'status': 'skipped: configure your world seed', 'results': [], 'leads': []}
    try:
        adapter = load_seed_adapter()
        with adapter.SeedMapperEngine(seed=int(cfg['seed'])) as engine:
            result = search_boundaries(engine, pairs, cfg, notify)
        result['results'] = []
        return result
    except Exception as exc:
        return {'status': 'unavailable', 'detail': str(exc), 'results': [], 'leads': []}


def zoom_biome_observations(image_bytes, results, cfg, notify=lambda _: None):
    """Recheck terrain at a larger display scale when biome hints are insufficient."""
    with Image.open(BytesIO(image_bytes)) as source:
        image = source.convert('RGB')
    if min(image.size) < 128:
        return results, {'status': 'skipped: image too small'}
    boxes = []
    for doc in results.values():
        for category in ('scan_regions', 'biome_regions'):
            rows = doc.get(category)
            for row in rows if isinstance(rows, list) else []:
                box = row.get('box') if isinstance(row, dict) else None
                if (isinstance(box, list) and len(box) == 4 and
                    all(type(v) in (int, float) and 0 <= v <= 1 for v in box)
                    and box[2] > box[0] and box[3] > box[1]):
                    boxes.append(box)
    if not boxes:
        return results, {'status': 'skipped: no terrain region hints'}
    bounds = (max(0, min(b[0] for b in boxes)-.05), max(0, min(b[1] for b in boxes)-.05),
              min(1, max(b[2] for b in boxes)+.05), min(1, max(b[3] for b in boxes)+.05))
    w, h = image.size
    pixels = (round(bounds[0]*w), round(bounds[1]*h), round(bounds[2]*w), round(bounds[3]*h))
    crop = image.crop(pixels)
    if min(crop.size) < 64:
        return results, {'status': 'skipped: terrain crop too small'}
    factor = min(1.6, 2048/max(crop.size))
    crop = crop.resize((max(1, round(crop.width*factor)), max(1, round(crop.height*factor))),
                       Image.Resampling.LANCZOS)
    stream = BytesIO()
    crop.save(stream, 'PNG')
    notify('Vision: rechecking enlarged terrain for biome boundaries')
    try:
        zoomed, errors = analyze_providers(stream.getvalue(), dict(cfg, _vision_read_timeout=45), notify)
    except Exception as exc:
        return results, {'status': 'failed', 'detail': str(exc)[:180]}
    output = {name: dict(doc) for name, doc in results.items()}
    x0, y0, x1, y1 = pixels
    for name, doc in zoomed.items():
        if name not in output or doc.get('image_kind') != 'minecraft_view':
            continue
        rows = doc.get('biome_regions')
        mapped = []
        for row in rows if isinstance(rows, list) else []:
            box = row.get('box') if isinstance(row, dict) else None
            if not (isinstance(box, list) and len(box) == 4 and
                    all(type(v) in (int, float) and 0 <= v <= 1 for v in box)):
                continue
            mapped.append(dict(row, box=[(x0+box[0]*(x1-x0))/w, (y0+box[1]*(y1-y0))/h,
                                         (x0+box[2]*(x1-x0))/w, (y0+box[3]*(y1-y0))/h]))
        prior = output[name].get('biome_regions')
        output[name]['biome_regions'] = (prior if isinstance(prior, list) else []) + mapped
    return output, {'status': 'completed', 'crop_pixels': list(pixels), 'provider_errors': errors}


def cloud_support(candidate, cloud, alignment):
    """Only compare Z when the user supplied a calibrated world-space offset."""
    if not isinstance(alignment, dict) or not alignment.get('source') or not cloud.get('matches'):
        return None
    offset = alignment.get('world_z_offsets', {}).get(str(candidate['direction']))
    if type(offset) is not int or cloud.get('status') != 'completed':
        return None
    blocks = 8 if alignment.get('fast') is True else 12
    period = 256 * blocks
    target = candidate['z'] + offset
    if cloud.get('spawn_range') is not None and abs(target) > cloud['spawn_range']:
        return None
    # cf.py reports orientation of the input's top edge. The scanner rotates
    # local +Z clockwise from south, so its top edge points north/east/south/west.
    expected = {0: 'north', 90: 'east', 180: 'south', 270: 'west'}[candidate['direction']]
    for hit in cloud.get('matches', []):
        if hit['orientation'] == expected and (target + 4 - hit['pixel_y'] * blocks) % period == 0:
            return True
    return False if not cloud.get('truncated') else None


def cloud_direction_support(candidate, cloud):
    """Compare orientation only when the cloud mask shares the block grid."""
    if not cloud.get('grid_aligned') or not cloud.get('matches'):
        return None
    expected = {0: 'north', 90: 'east', 180: 'south', 270: 'west'}[candidate['direction']]
    if any(hit.get('orientation') == expected for hit in cloud['matches']):
        return True
    return None if cloud.get('truncated') else False


def rank_candidates(matches, seed_result, cloud, alignment=None):
    seed_rows = {(r['x'], r['y'], r['z'], r['direction']): r
                 for r in seed_result.get('results', [])}
    ranked = []
    for candidate in matches:
        key = tuple(candidate[k] for k in ('x', 'y', 'z', 'direction'))
        row = dict(seed_rows.get(key, candidate))
        row['cloud_support'] = cloud_support(candidate, cloud, alignment)
        row['cloud_direction_support'] = cloud_direction_support(candidate, cloud)
        # Prefer fewer contradictions, then more independent compatible evidence.
        # Structure attempts are weak context and never count as verification.
        row['rank_key'] = [row.get('mismatches', 0), row.get('biome_conflicts', 0),
                           int(row['cloud_support'] is False),
                           -row.get('biome_agreements', 0), -int(row['cloud_support'] is True),
                           -row.get('structure_support', 0),
                           int(row['cloud_direction_support'] is False),
                           -int(row['cloud_direction_support'] is True)]
        ranked.append(row)
    ranked.sort(key=lambda r: (r['rank_key'], r['x'], r['z'], r['direction'],
                               r['y'] if r['y'] is not None else -2147483649))
    tied = sum(r['rank_key'] == ranked[0]['rank_key'] for r in ranked) if ranked else 0
    return ranked, tied


def refine_viewport_box(image, hint):
    """Snap a vision hint to a dense rectangular image region in the UI."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    rgb = np.asarray(image.convert('RGB'))
    scale = min(1., 1920 / max(image.size))
    if scale < 1:
        rgb = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    hx0, hy0, hx1, hy1 = hint
    hint_area = (hx1-hx0)*(hy1-hy0)
    candidates = []
    for threshold in (85, 105):
        mask = (gray > threshold).astype(np.uint8) * 255
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((13, 13), np.uint8))
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        for x, y, bw, bh, area in stats[1:]:
            if (min(bw, bh) < 32 or not .6 <= bw/bh <= 4.5
                or bw*bh < .02*w*h or area/(bw*bh) < .58):
                continue
            box = (x/w, y/h, (x+bw)/w, (y+bh)/h)
            if box[0] < .01 and box[1] < .01 and box[2] > .99 and box[3] > .99:
                continue
            overlap = max(0, min(hx1, box[2])-max(hx0, box[0])) * max(0, min(hy1, box[3])-max(hy0, box[1]))
            box_area = (box[2]-box[0])*(box[3]-box[1])
            iou = overlap / (hint_area + box_area - overlap)
            if overlap / box_area < .75 or iou < .22:
                continue
            score = .7*iou + .3*area/(bw*bh)
            candidates.append((score, box))
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


def extract_embedded_view(image_bytes, results):
    """Crop a provider-localized Minecraft viewport without resizing its pixels."""
    image = Image.open(BytesIO(image_bytes)).convert('RGB')
    boxes = []
    for doc in results.values():
        if doc.get('image_kind') != 'application_ui':
            continue
        box = doc.get('embedded_view_box')
        if (isinstance(box, list) and len(box) == 4
            and all(type(v) in (int, float) and 0 <= v <= 1 for v in box)
            and box[2]-box[0] >= .08 and box[3]-box[1] >= .08):
            boxes.append(box)
    if not boxes:
        raise ValueError('The application screenshot contains no reliably localized Minecraft viewport. '
                         'Upload the original game image or crop to the game view.')
    def iou(a, b):
        overlap = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
        return overlap / ((a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - overlap)
    if any(iou(a, b) < .70 for a, b in combinations(boxes, 2)):
        raise ValueError('Vision providers disagree on the Minecraft viewport. Crop the game view and retry.')
    box = [sum(b[i] for b in boxes)/len(boxes) for i in range(4)]
    box = refine_viewport_box(image, box) or box
    pixels = (round(box[0]*image.width), round(box[1]*image.height),
              round(box[2]*image.width), round(box[3]*image.height))
    if pixels[2]-pixels[0] < 32 or pixels[3]-pixels[1] < 32:
        raise ValueError('The embedded Minecraft viewport is too small to analyze.')
    output = BytesIO()
    image.crop(pixels).save(output, 'PNG')
    return output.getvalue(), pixels


def texture_search_diagnostics(image_bytes, results, diagnostics):
    """Explain whether missing references or unmeasurable geometry blocked search."""
    with Image.open(BytesIO(image_bytes)) as image:
        size = list(image.size)
    suggested = set()
    for doc in results.values():
        for category in ('scan_regions', 'blocks'):
            rows = doc.get(category)
            for row in rows if isinstance(rows, list) else []:
                if isinstance(row, dict) and isinstance(row.get('block'), str):
                    suggested.add(row['block'])
    known = sorted(b for b in suggested if b in TOP_TEXTURES)
    available = [b for b in known if (REFERENCES / (TOP_TEXTURES[b] + '.png')).is_file()]
    return dict(diagnostics, image_size=size, reference_blocks_available=available,
                reference_blocks_missing=sorted(set(known)-set(available)),
                minimum_face_edge_px=12)


def analyze(image, cfg, notify=lambda _: None):
    results, errors = analyze_providers(image, cfg, notify)
    kinds = {doc.get('image_kind') for doc in results.values() if isinstance(doc.get('image_kind'), str)}
    source_view = None
    has_embedded_box = any(d.get('image_kind') == 'application_ui' and
                           isinstance(d.get('embedded_view_box'), list) for d in results.values())
    if 'application_ui' in kinds and ('minecraft_view' not in kinds or has_embedded_box):
        original_results, original_errors = results, errors
        image, box = extract_embedded_view(image, results)
        source_view = dict(box=list(box), providers=original_results, provider_errors=original_errors)
        notify('Extracted embedded Minecraft viewport; analyzing its original pixels')
        results, errors = analyze_providers(image, cfg, notify)
        if not any(d.get('image_kind') == 'minecraft_view' for d in results.values()):
            raise ValueError('The extracted viewport could not be confirmed as a Minecraft view.')
    results = {name: normalize_observations(doc) for name, doc in results.items()}
    from nexus_vision import (refine_faces, extract_grid, align_semantics,
                              recover_planar_grid, propose_region_faces)
    refined = refine_faces(image, results, REFERENCES, TOP_TEXTURES, SIDE_TEXTURES, notify)
    evidence = validate_evidence(refined, image)
    extraction_note = None
    diagnostics = {}
    if len(evidence['textures']) < 6:
        measured, extraction_note = extract_grid(image, results, REFERENCES, TOP_TEXTURES, notify)
        if measured and len(measured['textures']) > len(evidence['textures']):
            # A pixel-measured lattice has its own origin. Do not mix coordinates
            # from the provider's grid with this independently fitted grid.
            measured['clouds'] = [dict(c, grid_aligned=False) for c in evidence['clouds']]
            measured['rejected'] = evidence['rejected']
            evidence = align_semantics(measured, refined)
            extraction_note = 'Local pixel matching established the block lattice.'
        if len(evidence['textures']) < 6:
            planar = recover_planar_grid(image, refined, REFERENCES)
            if planar and len(planar['textures']) > len(evidence['textures']):
                planar['clouds'] = [dict(c, grid_aligned=False) for c in evidence['clouds']]
                planar['rejected'] = evidence.get('rejected', [])
                evidence = planar
                extraction_note = 'Local projective matching established a coplanar block lattice.'
        if len(evidence['textures']) < 6:
            faces, diagnostics = propose_region_faces(image, results, REFERENCES, TOP_TEXTURES, notify)
            if faces:
                planar = recover_planar_grid(image, {'local pixel matching': {'blocks': faces}}, REFERENCES)
                if planar and len(planar['textures']) > len(evidence['textures']):
                    planar['clouds'] = [dict(c, grid_aligned=False) for c in evidence['clouds']]
                    planar['rejected'] = evidence.get('rejected', [])
                    evidence = planar
                    extraction_note = 'Local edge and texture matching established a projected block lattice.'
    calibration = None if source_view else cfg.get('calibration')
    evidence['offsets'] = calibrated_offsets(calibration, image, evidence) if calibration else []
    if calibration:
        mask = calibrated_cloud_mask(calibration)
        if mask:
            evidence['clouds'] = [mask]
    diagnostics = texture_search_diagnostics(image, results, diagnostics)
    notify(f"Validated {len(evidence['textures'])} texture observations")
    root = DATA_ROOT / 'projects'
    root.mkdir(exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix='nexus_', dir=root))
    if source_view:
        (run_dir / 'extracted_view.png').write_bytes(image)
    report = {'providers': results, 'provider_errors': errors, 'evidence': evidence,
              'run_directory': str(run_dir), 'notes': [], 'vision_diagnostics': diagnostics,
              'source_view': source_view}
    if source_view:
        report['notes'].append('Analyzed the embedded Minecraft viewport. The extracted image is saved in the report folder.')
        if cfg.get('calibration'):
            report['notes'].append('Calibration was skipped because the analyzed image is a cropped viewport.')
    if extraction_note:
        report['notes'].append(extraction_note)
    if not evidence['textures']:
        available = diagnostics['reference_blocks_available']
        missing = diagnostics['reference_blocks_missing']
        if available:
            report['notes'].append('Reference textures are available, but no block lattice was verified. '
                'Use a closer, full-resolution view of several adjacent block tops or an aligned overhead view. '
                'Distant terrain can leave too few pixels per face.')
        elif missing:
            report['notes'].append('Missing reference textures for: ' + ', '.join(missing) +
                '. Import the matching vanilla textures in NEXUS.')
        else:
            report['notes'].append('The providers did not identify supported block textures. '
                'Use a closer view of exposed stone or other supported block tops.')
    if any(len(row['providers']) == 1 for row in evidence['textures']):
        report['notes'].append('Some textures use one provider with local pixel and grid checks.')
    if evidence['offsets'] and cfg.get('backend', 'auto') == 'gpu':
        report['notes'].append('Measured offsets omitted because the GPU backend does not support offsets.')
    if not evidence['textures'] and not evidence['offsets']:
        detail = 'No verified block filters or measured offsets. No GPU or CPU scan was started.'
        report['coordsfinder'] = {'status': 'skipped: insufficient evidence', 'detail': detail,
                                  'matches': [], 'truncated': False}
        notify('Engine CoordsFinder: skipped, no verified block filters')
    else:
        try:
            notify('Engine CoordsFinder: preparing block search')
            report['coordsfinder'], notes = run_coords_automatic(evidence, cfg, run_dir, notify)
            report['notes'].extend(notes)
            notify('Engine CoordsFinder: completed')
        except Exception as exc:
            report['coordsfinder'] = {'status': 'failed', 'detail': str(exc), 'matches': [], 'truncated': False}
            notify('Engine CoordsFinder: failed')
    try:
        notify('Engine CloudFinder: checking usable cloud evidence')
        report['cloudfinder'] = run_cloud(evidence['clouds'], cfg['spawn_range'], run_dir)
    except Exception as exc:
        report['cloudfinder'] = {'status': 'failed', 'detail': str(exc)}
    notify('Engine CloudFinder: ' + report['cloudfinder']['status'])
    matches = report['coordsfinder']['matches']
    notify('Engine SeedMapper: checking biome and structure evidence' if matches else
           'Engine SeedMapper: checking inferred biome boundaries')
    if matches:
        report['seedmapper'] = analyze_seed(matches, evidence, cfg['seed'], notify)
    else:
        from nexus_biomes import inferred_pairs
        biome_results = results
        if not inferred_pairs(results):
            biome_results, report['biome_zoom'] = zoom_biome_observations(image, results, cfg, notify)
        zoom = report.get('biome_zoom', {})
        report['seedmapper'] = explore_seed_biomes(biome_results, cfg, notify,
            allow_single=bool(zoom.get('provider_errors')))
        report['biome_regions'] = {name: doc.get('biome_regions', []) for name, doc in biome_results.items()}
    if report['seedmapper'].get('leads'):
        report['notes'].append('SeedMapper found approximate biome-boundary leads. '
            'These are unverified areas, not exact screenshot coordinates.')
        if any(p.get('single_provider') for p in report['seedmapper'].get('inferred_pairs', [])):
            report['notes'].append('Some biome hypotheses came from one provider after another provider failed.')
    notify('Engine SeedMapper: ' + report['seedmapper']['status'])
    alignment = calibration.get('cloud_alignment') if calibration else None
    ranked, tied = rank_candidates(matches, report['seedmapper'], report['cloudfinder'], alignment)
    report['candidates'], report['top_tied'] = ranked, tied
    report['verification'] = ('No candidate' if not ranked else
        'Ambiguous: equally supported candidates' if tied > 1 else
        'Best supported candidate; unverified')
    if report['coordsfinder'].get('truncated'):
        report['verification'] += ' (candidate limit reached; ranking incomplete)'
    (run_dir / 'evidence.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    (DATA_ROOT / 'last_evidence.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report

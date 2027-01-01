"""Pixel-verified, axis-aligned overhead texture extraction.

Vision providers suggest regions. OpenCV measures texture rotations and a
consistent block lattice. Perspective views are handled by the quad validator.
"""
from pathlib import Path


def propose_region_faces(image_bytes, results, reference_dir, textures, notify=lambda _: None):
    """Find measurable top-face quads inside vision hints using image edges.

    Hints only select a block reference and an area. All face geometry and
    texture scores come from the image. A separate lattice check is required.
    """
    try:
        import cv2
        import numpy as np
    except ImportError:
        return [], {'reason': 'OpenCV unavailable'}
    image = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        return [], {'reason': 'Image could not be decoded'}
    oh, ow = image.shape
    scale = min(1., 1920 / max(oh, ow))
    if scale < 1:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = image.shape
    regions = {}
    for name, doc in results.items():
        if doc.get('image_kind') != 'minecraft_view':
            continue
        for row in doc.get('scan_regions', []) if isinstance(doc.get('scan_regions'), list) else []:
            if not isinstance(row, dict):
                continue
            block, box, confidence = row.get('block'), row.get('box'), row.get('confidence')
            if (not isinstance(block, str) or block not in textures
                or type(confidence) not in (int, float) or not .70 <= confidence <= 1
                or not isinstance(box, list) or len(box) != 4
                or not all(type(v) in (int, float) and 0 <= v <= 1 for v in box)):
                continue
            x0, y0, x1, y1 = round(box[0]*w), round(box[1]*h), round(box[2]*w), round(box[3]*h)
            if x1-x0 < 12 or y1-y0 < 12:
                continue
            key = (block, x0, y0, x1, y1)
            regions.setdefault(key, set()).add(name)
    selected = sorted(regions, key=lambda k: -len(regions[k]))[:8]
    found, tested, refs = [], 0, {}
    dst = np.float32([[0, 0], [16, 0], [16, 16], [0, 16]])
    for block, x0, y0, x1, y1 in selected:
        notify(f'Local perspective matching: {block}')
        if block not in refs:
            path = reference_dir / (textures[block]+'.png')
            ref = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE) if path.is_file() else None
            refs[block] = ([np.rot90(ref, -k).copy().astype(np.float32) for k in range(4)]
                           if ref is not None and ref.shape == (16, 16) and ref.std() >= 4 else [])
        if not refs[block]:
            continue
        roi = image[y0:y1, x0:x1]
        blur = cv2.GaussianBlur(roi, (3, 3), 0)
        candidates = []
        for low, high in ((35, 100), (70, 180)):
            edges = cv2.Canny(blur, low, high)
            contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            for contour in contours:
                area = cv2.contourArea(contour)
                if not 150 <= area <= roi.size * .45:
                    continue
                poly = cv2.approxPolyDP(contour, .025 * cv2.arcLength(contour, True), True)
                if len(poly) != 4 or not cv2.isContourConvex(poly):
                    continue
                pts = poly.reshape(4, 2).astype(np.float32)
                center = pts.mean(axis=0)
                pts = pts[np.argsort(np.arctan2(pts[:, 1]-center[1], pts[:, 0]-center[0]))]
                pts = np.roll(pts, -int(np.argmin(pts.sum(axis=1))), axis=0)
                sides = np.linalg.norm(pts-np.roll(pts, 1, axis=0), axis=1)
                if sides.min() < 12 or sides.max()/sides.min() > 5:
                    continue
                candidates.append((area, pts))
        for _, pts in sorted(candidates, key=lambda item: -item[0])[:1500]:
            tested += 1
            matrix = cv2.getPerspectiveTransform(pts, dst)
            sample = cv2.warpPerspective(roi, matrix, (16, 16)).astype(np.float32)
            if sample.std() < 4:
                continue
            scores = sorted((float(cv2.matchTemplate(sample, ref, cv2.TM_CCOEFF_NORMED)[0, 0])
                             for ref in refs[block]), reverse=True)
            if scores[0] < .86 or scores[0]-scores[1] < .10:
                continue
            global_pts = pts + np.float32([x0, y0])
            duplicate = False
            for previous in found:
                other = np.float32(previous['corners']) * scale
                overlap, _ = cv2.intersectConvexConvex(global_pts, other)
                union = cv2.contourArea(global_pts) + cv2.contourArea(other) - overlap
                if union > 0 and overlap / union > .55:
                    duplicate = True
                    break
            if duplicate:
                continue
            found.append(dict(block=block, face='top', x=0, y=0, z=0,
                corners=(global_pts / scale).round(2).tolist(), confidence=.9,
                evidence='Image edge quadrilateral matched to canonical texture'))
            if len(found) >= 100:
                return found, dict(regions=len(selected), quads_tested=tested, matched_faces=len(found))
    return found, dict(regions=len(selected), quads_tested=tested, matched_faces=len(found))


def refine_faces(image_bytes, results, reference_dir, top_textures, side_textures, notify=lambda _: None):
    """Refine approximate vision quadrilaterals against canonical texture pixels."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return results
    image = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        return results
    height, width = image.shape
    target = np.float32([[0, 0], [16, 0], [16, 16], [0, 16]])
    cache = {}
    def refine(row):
        if not isinstance(row, dict):
            return row
        block, face = row.get('block'), row.get('face', 'top')
        mapping = top_textures if face == 'top' else side_textures if face == 'side' else {}
        if not isinstance(block, str) or block not in mapping:
            return row
        try:
            initial = np.asarray(row['corners'], dtype=np.float32)
        except (KeyError, ValueError, TypeError):
            return row
        if initial.shape != (4, 2) or not np.isfinite(initial).all():
            return row
        edges = np.linalg.norm(initial - np.roll(initial, 1, axis=0), axis=1)
        if edges.min() < 12 or edges.max() / edges.min() > 8:
            return row
        path = reference_dir / (mapping[block] + '.png')
        if not path.is_file():
            return row
        cache_key = (block, face)
        if cache_key not in cache:
            ref = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if ref is None or ref.shape != (16, 16) or ref.std() < 4:
                return row
            cache[cache_key] = [np.rot90(ref, -i).copy().astype(np.float32) for i in range(4)]
        refs = cache[cache_key]
        def evaluate(points):
            if (points[:, 0].min() < 0 or points[:, 1].min() < 0 or
                points[:, 0].max() >= width or points[:, 1].max() >= height or
                not cv2.isContourConvex(points.reshape(-1, 1, 2))):
                return -1., 0, 0.
            matrix = cv2.getPerspectiveTransform(points.astype(np.float32), target)
            sample = cv2.warpPerspective(image, matrix, (16, 16), flags=cv2.INTER_LINEAR).astype(np.float32)
            scores = [float(cv2.matchTemplate(sample, ref, cv2.TM_CCOEFF_NORMED)[0, 0]) for ref in refs]
            if face == 'side':
                scores = [max(scores[0], scores[2]), max(scores[1], scores[3])]
            order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
            return scores[order[0]], order[0], scores[order[0]] - scores[order[1]]
        points = initial.copy()
        score, _, _ = evaluate(points)
        # Search small translations and scales, then refine individual corners.
        step = float(edges.min())
        center = initial.mean(axis=0)
        for scale in (.85, 1., 1.15):
            for dx in (-.2, 0, .2):
                for dy in (-.2, 0, .2):
                    trial = center + (initial-center)*scale + np.float32([dx*step, dy*step])
                    value, _, _ = evaluate(trial)
                    if value > score:
                        score, points = value, trial
        for delta in (max(2., step*.08), max(1., step*.03), 1.):
            for i in range(4):
                for axis in range(2):
                    for sign in (-1, 1):
                        trial = points.copy()
                        trial[i, axis] += sign*delta
                        value, _, _ = evaluate(trial)
                        if value > score:
                            score, points = value, trial
        score, _, margin = evaluate(points)
        if score < .82 or margin < .10 or np.linalg.norm(points-initial, axis=1).max() > step*.45:
            return row
        return dict(row, corners=points.round(2).tolist(), pixel_refined=True)

    output = {}
    for name, doc in results.items():
        rows = doc.get('blocks')
        if isinstance(rows, list):
            notify(f'Refining {name} block faces locally')
            output[name] = dict(doc, blocks=[refine(r) for r in rows[:80]])
        else:
            output[name] = doc
    return output


def extract_grid(image_bytes, results, reference_dir, textures, notify=lambda _: None):
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None, 'OpenCV unavailable; install requirements.txt'

    eligible = [(name, doc) for name, doc in results.items()
                if doc.get('image_kind') == 'minecraft_view'
                and doc.get('perspective') == 'top_down'
                and doc.get('screen_grid_aligned') is True]
    if not eligible:
        return None, 'No aligned overhead view confirmed by vision providers'
    # Conflicting camera classifications make screen-aligned matching unsafe.
    if len(eligible) < min(2, len(results)):
        return None, 'Providers disagree on overhead grid alignment'

    image = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        return None, 'Cannot decode screenshot'
    original_h, original_w = image.shape
    factor = min(1.0, 1920 / max(original_w, original_h))
    if factor < 1:
        image = cv2.resize(image, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    height, width = image.shape
    regions = []
    for provider, doc in eligible:
        for row in doc.get('scan_regions', []) if isinstance(doc.get('scan_regions'), list) else []:
            if not isinstance(row, dict):
                continue
            block, box, confidence = row.get('block'), row.get('box'), row.get('confidence')
            if not isinstance(block, str) or block not in textures or type(confidence) not in (int, float):
                continue
            if confidence < .70 or not isinstance(box, list) or len(box) != 4:
                continue
            if not all(type(v) in (int, float) and 0 <= v <= 1 for v in box):
                continue
            x0, y0, x1, y1 = (round(box[0]*width), round(box[1]*height),
                              round(box[2]*width), round(box[3]*height))
            if x1-x0 < 12 or y1-y0 < 12 or not (reference_dir / (textures[block]+'.png')).is_file():
                continue
            regions.append((block, x0, y0, x1, y1, provider))
    if not regions:
        return None, 'No usable block regions suggested'
    # Bound work and avoid duplicate provider regions.
    unique = {}
    for block, x0, y0, x1, y1, provider in regions:
        key = (block, x0, y0, x1, y1)
        unique.setdefault(key, set()).add(provider)
    regions = sorted(unique.items(), key=lambda item: -len(item[1]))[:8]
    refs = {}
    for (block, *_), _providers in regions:
        if block not in refs:
            ref = cv2.imread(str(reference_dir / (textures[block]+'.png')), cv2.IMREAD_GRAYSCALE)
            if ref is not None and ref.shape == (16, 16) and float(ref.std()) >= 4:
                refs[block] = [np.rot90(ref, -r).copy() for r in range(4)]
    best = None
    for size in (8, 12, 16, 20, 24, 32, 40, 48, 64, 80):
        notify(f'Local texture matching: {size}px blocks')
        detections = []
        for (block, x0, y0, x1, y1), providers in regions:
            if block not in refs or x1-x0 < size or y1-y0 < size:
                continue
            roi = image[y0:y1, x0:x1]
            rw, rh = round(roi.shape[1]*16/size), round(roi.shape[0]*16/size)
            if min(rw, rh) < 16 or rw*rh > 3_000_000:
                continue
            roi = cv2.resize(roi, (rw, rh), interpolation=cv2.INTER_AREA if size >= 16 else cv2.INTER_LINEAR)
            scores = np.stack([cv2.matchTemplate(roi, ref, cv2.TM_CCOEFF_NORMED)
                               for ref in refs[block]])
            top = scores.max(axis=0)
            second = np.partition(scores, -2, axis=0)[-2]
            peaks = (top >= .86) & ((top-second) >= .10) & (top >= cv2.dilate(top, np.ones((5, 5), np.uint8)))
            ys, xs = np.where(peaks)
            order = sorted(zip(xs.tolist(), ys.tolist()), key=lambda p: -float(top[p[1], p[0]]))[:40]
            sx, sy = (x1-x0)/rw, (y1-y0)/rh
            for x, y in order:
                left, top_y = x0+x*sx, y0+y*sy
                detections.append(dict(left=left, top=top_y, w=16*sx, h=16*sy, block=block,
                    variant=int(scores[:, y, x].argmax()), score=float(top[y, x]),
                    providers=sorted(providers)))
        # Fit a shared lattice to measured face boundaries.
        detections.sort(key=lambda d: -d['score'])
        detections = detections[:240]
        for anchor in detections:
            cells = {}
            for d in detections:
                gx = round((d['left']-anchor['left'])/size)
                gz = round((d['top']-anchor['top'])/size)
                if (abs(d['left']-anchor['left']-gx*size) > max(1.5, size*.09)
                    or abs(d['top']-anchor['top']-gz*size) > max(1.5, size*.09)):
                    continue
                cells.setdefault((gx, gz), d)
            if len(cells) < 6 or len({p[0] for p in cells}) < 2 or len({p[1] for p in cells}) < 2:
                continue
            quality = (len(cells), sum(d['score'] for d in cells.values())/len(cells))
            if best is None or quality > best[0]:
                best = quality, cells, size
    if best is None:
        return None, 'Pixel matching found no reliable two-dimensional block lattice'
    _, cells, size = best
    origin = min(cells, key=lambda p: (p[1], p[0]))
    rows = []
    def corners(d):
        x, y, w, h = d['left']/factor, d['top']/factor, d['w']/factor, d['h']/factor
        return [[x, y], [x+w, y], [x+w, y+h], [x, y+h]]
    for (gx, gz), d in sorted(cells.items()):
        rows.append(dict(x=gx-origin[0], y=0, z=gz-origin[1], block=d['block'],
            variant=d['variant'], face='top', providers=['local pixel matching', *d['providers']],
            correlation=round(d['score'], 4)))
    return dict(textures=rows, origin_corners=corners(cells[origin]), biomes=[], structures=[],
                offsets=[], source='local overhead lattice', pixel_block_size=size/factor), None


def align_semantics(evidence, results):
    """Map provider biome/structure hints onto a measured overhead lattice.

    The provider's origin must coincide with a measured block of the same
    type, and its axes must follow the measured screen grid.
    """
    import math
    from itertools import product
    import nexus_core as core
    origin = evidence['origin_corners']
    size = evidence['pixel_block_size']
    ox = sum(p[0] for p in origin)/4
    oy = sum(p[1] for p in origin)/4
    cells = {(r['x'], r['z']): r['block'] for r in evidence['textures']}
    biome_votes, structure_votes, aligned = {}, {}, []
    for name, doc in results.items():
        rows = doc.get('blocks', [])
        anchor = next((r for r in rows if isinstance(r, dict) and core.position(r) == (0, 0, 0)
                       and r.get('face', 'top') == 'top'), None) if isinstance(rows, list) else None
        if not anchor or not isinstance(anchor.get('corners'), list):
            continue
        try:
            corners = anchor['corners']
            cx, cy = sum(p[0] for p in corners)/4, sum(p[1] for p in corners)/4
            gx, gz = round((cx-ox)/size), round((cy-oy)/size)
            if (math.hypot(cx-(ox+gx*size), cy-(oy+gz*size)) > .25*size
                or cells.get((gx, gz)) != anchor.get('block') or len(corners) != 4):
                continue
            u = [corners[1][i]-corners[0][i] for i in (0, 1)]
            v = [corners[3][i]-corners[0][i] for i in (0, 1)]
            axes = [(1, 0), (0, 1), (-1, 0), (0, -1)]
            if min(max(a[0]*vec[0]+a[1]*vec[1] for a in axes) / math.hypot(*vec)
                   for vec in (u, v)) < .94:
                continue
            u = max(axes, key=lambda a: a[0]*u[0]+a[1]*u[1])
            v = max(axes, key=lambda a: a[0]*v[0]+a[1]*v[1])
            if u[0]*v[1]-u[1]*v[0] != 1:
                continue
        except (TypeError, IndexError, ValueError, ZeroDivisionError):
            continue
        aligned.append(name)
        def transform(x, z):
            return gx + x*u[0]+z*v[0], gz + x*u[1]+z*v[1]
        for row in doc.get('biomes', []) if isinstance(doc.get('biomes'), list) else []:
            if not core.valid_row(row) or row['confidence'] < .82:
                continue
            pos, biome = core.position(row), row.get('id')
            if not pos or pos[1] != 0 or not isinstance(biome, str):
                continue
            x, z = transform(pos[0], pos[2])
            if (x, z) in cells and biome.replace('_', '').isalnum() and len(biome) <= 64:
                biome_votes.setdefault(((x, 0, z), biome), set()).add(name)
        for row in doc.get('structures', []) if isinstance(doc.get('structures'), list) else []:
            if not core.valid_row(row) or row['confidence'] < .82:
                continue
            kind, radius = row.get('type'), row.get('radius')
            if (not isinstance(kind, str) or kind not in core.STRUCTURES or
                not all(type(row.get(k)) is int and -127 <= row[k] <= 127 for k in ('x', 'z'))
                or not core.number(radius, 1, 128)):
                continue
            x, z = transform(row['x'], row['z'])
            structure_votes.setdefault((x, z, int(radius), kind), set()).add(name)
    needed = min(2, len(aligned)) or 1
    evidence['biomes'] = [dict(position=p, id=b, providers=sorted(v), status='inferred')
                          for (p, b), v in biome_votes.items() if len(v) >= needed]
    evidence['structures'] = [dict(x=x, z=z, radius=r, type=k, providers=sorted(v))
                              for (x, z, r, k), v in structure_votes.items() if len(v) >= needed]
    return evidence


def recover_planar_grid(image_bytes, results, reference_dir):
    """Recover an oblique coplanar lattice from measured face quadrilaterals.

    Positions are derived from the projected grid, never from model-supplied
    block offsets. Faces that cannot be measured against a texture are excluded.
    """
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    import nexus_core as core
    from PIL import Image
    from io import BytesIO
    image = Image.open(BytesIO(image_bytes)).convert('RGB')
    best = None
    for provider, doc in results.items():
        faces = []
        for row in doc.get('blocks', []) if isinstance(doc.get('blocks'), list) else []:
            if not core.valid_row(row) or row['confidence'] < .75 or row.get('face', 'top') != 'top':
                continue
            corners = row.get('corners')
            plane = core.grid_projection(corners)
            if not plane or not core.match_texture(image, row, reference_dir):
                continue
            pts = np.asarray(corners, dtype=np.float32)
            if min(np.linalg.norm(pts-np.roll(pts, 1, axis=0), axis=1)) < 12:
                continue
            faces.append(row)
        for anchor in faces[:8]:
            src = np.float32(anchor['corners'])
            dst = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]])
            transform = cv2.getPerspectiveTransform(src, dst)
            cells = {}
            for row in faces:
                pts = np.float32(row['corners']).reshape(1, 4, 2)
                projected = cv2.perspectiveTransform(pts, transform)[0]
                center = projected.mean(axis=0)
                if not np.isfinite(center).all():
                    continue
                x, z = (int(round(float(v)-.5)) for v in center)
                if max(abs(x), abs(z)) > 127:
                    continue
                expected = dst + np.float32([x, z])
                choices = [(float(np.max(np.linalg.norm(np.roll(projected, -k, axis=0)-expected, axis=1))), k)
                           for k in range(4)]
                error, turn = min(choices)
                if error > .18:
                    continue
                corners = np.roll(np.float32(row['corners']), -turn, axis=0).tolist()
                measured = core.match_texture(image, dict(row, corners=corners), reference_dir)
                if measured:
                    cells.setdefault((x, z), dict(x=x, y=0, z=z, block=row['block'],
                        variant=measured['variant'], face='top', correlation=measured['correlation'],
                        providers=['local projective grid', provider], corners=corners))
            if len(cells) < 6 or len({p[0] for p in cells}) < 2 or len({p[1] for p in cells}) < 2:
                continue
            score = (len(cells), sum(r['correlation'] for r in cells.values())/len(cells))
            if best is None or score > best[0]:
                best = score, cells
    if not best:
        return None
    _, cells = best
    origin = cells.get((0, 0))
    if not origin:
        return None
    return dict(textures=list(cells.values()), origin_corners=origin['corners'], biomes=[],
                structures=[], offsets=[], source='local projective grid')

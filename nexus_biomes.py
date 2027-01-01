"""Bounded exploratory SeedMapper search for inferred biome boundaries."""
from itertools import combinations
import math

BIOMES = frozenset("""
plains sunflower_plains snowy_plains ice_spikes desert swamp mangrove_swamp
forest flower_forest birch_forest old_growth_birch_forest dark_forest
taiga snowy_taiga old_growth_pine_taiga old_growth_spruce_taiga
savanna savanna_plateau windswept_savanna jungle sparse_jungle bamboo_jungle
badlands eroded_badlands wooded_badlands river frozen_river beach snowy_beach
stony_shore ocean deep_ocean warm_ocean lukewarm_ocean deep_lukewarm_ocean
cold_ocean deep_cold_ocean frozen_ocean deep_frozen_ocean meadow grove
snowy_slopes frozen_peaks jagged_peaks stony_peaks windswept_hills
windswept_gravelly_hills windswept_forest cherry_grove pale_garden
""".split())


def inferred_pairs(providers, allow_single=False):
    """Find independently suggested neighboring biome regions in image space."""
    votes, strong_votes = {}, {}
    for provider, doc in providers.items():
        regions = []
        rows = doc.get('biome_regions')
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            name, box, confidence = row.get('id'), row.get('box'), row.get('confidence')
            if (not isinstance(name, str) or name not in BIOMES or type(confidence) not in (int, float) or
                not .80 <= confidence <= 1 or not isinstance(row.get('evidence'), str)
                or not row['evidence'].strip() or not isinstance(box, list) or len(box) != 4
                or not all(type(v) in (int, float) and 0 <= v <= 1 for v in box)
                or box[0] >= box[2] or box[1] >= box[3]):
                continue
            regions.append((name, box, confidence))
        for (a, p, ca), (b, q, cb) in combinations(regions, 2):
            if a == b:
                continue
            dx = max(0, p[0]-q[2], q[0]-p[2])
            dy = max(0, p[1]-q[3], q[1]-p[3])
            if math.hypot(dx, dy) <= .04:
                votes.setdefault(tuple(sorted((a, b))), set()).add(provider)
                if min(ca, cb) >= .90:
                    strong_votes.setdefault(tuple(sorted((a, b))), set()).add(provider)
    required = min(2, len(providers)) or 1
    return [dict(biomes=list(pair), providers=sorted(names),
                 single_provider=len(names) < 2)
            for pair, names in sorted(votes.items()) if len(names) >= required
            or (allow_single and strong_votes.get(pair))]


def search_boundaries(engine, pairs, cfg, notify=lambda _: None, budget=16384):
    """Sample bounded X/Z space and refine transitions. Leads remain hypotheses."""
    wanted = {tuple(p['biomes']) for p in pairs}
    if not wanted:
        return dict(status='skipped: no corroborated biome boundaries', leads=[])
    x0, x1, z0, z1 = (cfg[k] for k in ('x_min', 'x_max', 'z_min', 'z_max'))
    bounds = [x0, x1, z0, z1, cfg['y_min'], cfg['y_max']]
    if (not all(type(v) is int and -2147483648 <= v <= 2147483647 for v in bounds)
        or not (x0 < x1 and z0 < z1 and cfg['y_min'] < cfg['y_max']) or budget < 4):
        raise ValueError('Invalid biome search bounds')
    y = max(cfg['y_min'], min(64, cfg['y_max']-1))
    step = 16
    while math.ceil((x1-x0)/step)*math.ceil((z1-z0)/step) > budget:
        step *= 2
    cache = {}
    def sample(x, z):
        key = (x, z)
        if key not in cache:
            name = engine.biome_at(x, y, z)['biome']
            cache[key] = str(name).lower().removeprefix('minecraft:').replace(' ', '_')
        return cache[key]
    previous = {}
    transitions = []
    count = 0
    for x in range(x0, x1, step):
        current = {}
        for z in range(z0, z1, step):
            name = sample(x, z)
            current[z] = name
            count += 1
            if count % 1024 == 0:
                notify(f'SeedMapper biome sampling: {count} points')
            for other, point in ((current.get(z-step), (x, z-step)),
                                 (previous.get(z), (x-step, z))):
                if other is not None and tuple(sorted((name, other))) in wanted:
                    if len(transitions) < 256:
                        transitions.append((point, (x, z), other, name))
        previous = current
    leads = []
    for a, b, left, right in transitions:
        # A third biome can lie between the sampled points.
        while abs(a[0]-b[0]) + abs(a[1]-b[1]) > 16:
            mid = ((a[0]+b[0])//2, (a[1]+b[1])//2)
            if mid == a or mid == b:
                break
            name = sample(*mid)
            if name == left:
                a = mid
            elif name == right:
                b = mid
            else:
                break
        else:
            name = None
        if abs(a[0]-b[0]) + abs(a[1]-b[1]) > 16:
            continue
        x, z = (a[0]+b[0])//2, (a[1]+b[1])//2
        if any(math.hypot(x-r['x'], z-r['z']) < 256 for r in leads):
            continue
        leads.append(dict(x=x, y=y, z=z, biomes=sorted((left, right)),
                          endpoints=[list(a), list(b)], status='approximate boundary'))
        if len(leads) >= 20:
            break
    return dict(status='completed: approximate biome search', leads=leads,
                sample_spacing=step, sampled_points=len(cache), inferred_pairs=pairs,
                exhaustive=False)

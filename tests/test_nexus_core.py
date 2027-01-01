import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
import nexus_core as core


def image_bytes(image):
    out = BytesIO()
    image.save(out, 'PNG')
    return out.getvalue()


class EvidenceTests(unittest.TestCase):
    def test_no_verified_filters_skips_engine_before_gpu_start(self):
        providers = {'Test': dict(image_kind='minecraft_view', perspective='oblique',
                                  blocks=[], scan_regions=[], clouds=None)}
        messages = []
        with patch.object(core, 'ROOT', self.path), patch.object(core, 'DATA_ROOT', self.path), \
             patch.object(core, 'analyze_providers', return_value=(providers, {})), \
             patch.object(core, 'run_coords_automatic') as search:
            report = core.analyze(self.data, dict(spawn_range=1000, seed=0), messages.append)
        search.assert_not_called()
        self.assertEqual(report['coordsfinder']['status'], 'skipped: insufficient evidence')
        self.assertFalse(any('starting GPU' in message for message in messages))
        self.assertEqual(report['vision_diagnostics']['image_size'], [64, 64])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=core.ROOT / 'projects')
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        # Synthetic unit-test scene using the actual imported texture reference.
        with Image.open(core.REFERENCES / 'stone.png') as ref:
            self.ref = ref.convert('RGB')
        self.scene = self.ref.rotate(-90).resize((64, 64), Image.Resampling.NEAREST)
        self.data = image_bytes(self.scene)
        self.row = dict(x=0, y=0, z=0, block='stone', face='top',
                        corners=[[0, 0], [63, 0], [63, 63], [0, 63]],
                        confidence=.95, evidence='test texture')
        self.doc = dict(grid_calibrated=True, grid_evidence='test grid', blocks=[self.row])
        self.cfg = dict(x_min=-10, x_max=10, y_min=0, y_max=4, z_min=-10, z_max=10,
                        gpu_tile=2048, threads=2)

    def test_rotation_is_measured_from_pixels(self):
        measured = core.match_texture(self.scene, self.row)
        self.assertIsNotNone(measured)
        self.assertEqual(measured['variant'], 1)

    def test_consensus_and_conflict(self):
        ev = core.validate_evidence({'A': self.doc, 'B': self.doc}, self.data)
        self.assertEqual(len(ev['textures']), 1)
        self.assertEqual(ev['textures'][0]['providers'], ['A', 'B'])
        corners = self.row['corners']
        different = dict(self.doc, blocks=[dict(self.row, corners=corners[1:] + corners[:1])])
        ev = core.validate_evidence({'A': self.doc, 'B': different}, self.data)
        self.assertEqual(ev['textures'], [])

    def test_unusable_provider_grid_allows_labeled_fallback(self):
        ev = core.validate_evidence({'A': self.doc, 'B': dict(grid_calibrated=False)}, self.data)
        self.assertEqual(ev['textures'][0]['providers'], ['A'])

    def test_invalid_or_missing_reference_rejected(self):
        self.assertIsNone(core.match_texture(self.scene, dict(self.row, block=[])))
        self.assertIsNone(core.match_texture(self.scene, dict(self.row, corners=[[0, 0]] * 4)))
        self.assertIsNone(core.match_texture(self.scene, self.row, self.path))

    def test_config_and_measured_offsets(self):
        ev = core.validate_evidence({'A': self.doc}, self.data)
        cal = dict(source='manual measurement', image_sha256=hashlib.sha256(self.data).hexdigest(),
                   origin_corners=self.row['corners'], offsets=[
                       dict(x=1, y=0, z=0, nibbles=[3, None, 9], measurement='test fixture')])
        ev['offsets'] = core.calibrated_offsets(cal, self.data, ev)
        self.assertNotIn('[offsets]', core.make_config(ev, self.cfg))
        self.assertIn('1 0 0 | 3 * 9', core.make_config(ev, dict(self.cfg, backend='cpu')))
        with self.assertRaises(ValueError):
            core.calibrated_offsets(cal, b'wrong', ev)
        with self.assertRaises(ValueError):
            core.calibrated_offsets(dict(cal, offsets=[dict(cal['offsets'][0], nibbles=[16, 0, 0])]),
                                    self.data, ev)

    def test_parse_output_and_unknown_y(self):
        path = self.path / 'matches.txt'
        path.write_text('Found with 0 mismatch(es)! (1, ?, 2), direction 90\n'
                        'Found with 0 mismatch(es)! (1, ?, 2), direction 90\n'
                        'Found with 0 mismatch(es)! (99, 1, 2), direction 0\n')
        rows, truncated = core.parse_matches(path, self.cfg)
        self.assertFalse(truncated)
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]['y'])
        path.write_text('Found with 0 mismatch(es)! (1, 0, 2), direction 90\n')
        rows, _ = core.parse_matches(path, self.cfg, unknown_y=True)
        self.assertIsNone(rows[0]['y'])

    def test_rank_ties_and_optional_evidence(self):
        matches = [dict(x=x, y=None, z=2, direction=0, mismatches=0) for x in (1, 2)]
        ranked, tied = core.rank_candidates(matches, {'results': []}, {'status': 'skipped'})
        self.assertEqual(tied, 2)
        self.assertIsNone(ranked[0]['cloud_support'])
        cloud = dict(status='completed', matches=[dict(orientation='north', pixel_y=1)])
        self.assertIsNone(core.cloud_support(matches[0], cloud, None))
        alignment = dict(source='manual test', world_z_offsets={'0': 6})
        self.assertTrue(core.cloud_support(matches[0], cloud, alignment))

    def test_provider_failure_falls_back(self):
        def call(name, image, cfg):
            if name == 'Gemini':
                raise RuntimeError('offline')
            return self.doc
        with patch.object(core, 'call_provider', side_effect=call):
            results, errors = core.analyze_providers(self.data,
                dict(gemini_api_key='test', groq_api_key='test',
                     gemini_model='test', groq_model='test'))
        self.assertEqual(list(results), ['Groq'])
        self.assertIn('Gemini', errors)

    def test_provider_selection(self):
        cfg = dict(gemini_api_key='a', gemini_model='m', groq_api_key='b', groq_model='m',
                   provider_enabled={'Gemini': False})
        self.assertEqual(core.configured_providers(cfg), ['Groq'])

    def test_automatic_gpu_retry_is_visible(self):
        events = []
        with patch.object(core, 'run_coords', side_effect=[core.ScanFailure('GPU error'),
                                                          {'status': 'completed'}]) as run:
            result, notes = core.run_coords_automatic(dict(textures=[{}]),
                dict(backend='auto'), self.path, events.append)
        self.assertEqual(result['status'], 'completed')
        self.assertIn('GPU error', notes[0])
        self.assertEqual(run.call_args_list[0].args[1]['backend'], 'gpu')
        self.assertEqual(run.call_args_list[1].args[1]['backend'], 'cpu')
        self.assertTrue(any('retrying on CPU' in e for e in events))

    def test_cloud_orientation_requires_shared_grid(self):
        candidate = dict(direction=90)
        cloud = dict(matches=[dict(orientation='east')], grid_aligned=False)
        self.assertIsNone(core.cloud_direction_support(candidate, cloud))
        self.assertTrue(core.cloud_direction_support(candidate, dict(cloud, grid_aligned=True)))

    def test_cloud_masks_require_real_density(self):
        bad = dict(rows=['????', '????'], view='top', confidence=.99, evidence='test')
        ev = core.validate_evidence({'A': dict(self.doc, clouds=bad)}, self.data)
        self.assertEqual(ev['clouds'], [])

    def test_cloud_masks_keep_only_agreed_calibrated_cells(self):
        mask = dict(rows=['1100', '1100', '0011', '0011'], view='top', confidence=.95,
                    evidence='test', grid_aligned=True, grid_evidence='same calibrated grid')
        other = dict(mask, rows=['1100', '1101', '0011', '0011'])
        ev = core.validate_evidence({'A': dict(self.doc, clouds=mask),
                                     'B': dict(self.doc, clouds=other)}, self.data)
        self.assertEqual(ev['clouds'][0]['rows'][1], '110?')
        self.assertTrue(ev['clouds'][0]['grid_aligned'])

    def test_seed_native_smoke(self):
        adapter = core.load_seed_adapter()
        with adapter.SeedMapperEngine(seed=-123456789) as engine:
            self.assertIn('biome', engine.biome_at(1200, 64, -800))
            attempt = engine.structure_attempt(5, 0, 0)
            self.assertIsNotNone(attempt)
            self.assertIsInstance(engine.structure_biome_viable(5, attempt['x'], attempt['z']), bool)

    def test_seed_analysis_keeps_unknown_height(self):
        candidates = [dict(x=1200, y=None, z=-800, direction=90, mismatches=0)]
        result = core.analyze_seed(candidates, dict(biomes=[], structures=[]), -123456789)
        self.assertEqual(result['status'], 'completed')
        row = result['results'][0]
        self.assertIsNone(row['y'])
        self.assertEqual(row['nearby_biome_samples'], [])
        self.assertIn('village', row['structure_attempts'])

    def test_side_filter_uses_two_states(self):
        row = dict(self.row, face='side')
        measured = core.match_texture(self.scene, row)
        self.assertIsNotNone(measured)
        self.assertEqual(measured['variant'], 1)
        config = core.make_config(dict(textures=[dict(row, variant=1)]), self.cfg)
        self.assertIn('0 0 0 | 1 side', config)

    def test_grid_projection_rejects_invented_positions(self):
        corners = [[20, 20], [40, 20], [40, 40], [20, 40]]
        plane = core.grid_projection(corners)
        row = dict(x=1, y=0, z=0, face='top',
                   corners=[[40, 20], [60, 20], [60, 40], [40, 40]])
        self.assertTrue(core.geometry_matches(row, plane))
        self.assertFalse(core.geometry_matches(dict(row, x=5), plane))
        self.assertFalse(core.geometry_matches(dict(row, y=1), plane))
        self.assertIsNone(core.grid_projection(list(reversed(corners))))
        vertical = core.vertical_projection(plane, [[20, 40], [40, 40], [40, 50], [20, 50]])
        self.assertIsNotNone(vertical)
        self.assertAlmostEqual(vertical(0, 1, -1)[1], 50, places=4)


if __name__ == '__main__':
    unittest.main()

import unittest
from unittest.mock import patch
from io import BytesIO
from PIL import Image
import nexus_core as core
from nexus_biomes import inferred_pairs, search_boundaries


def regions():
    return [dict(id='plains', box=[0, 0, .5, 1], confidence=.9, evidence='test'),
            dict(id='river', box=[.5, 0, 1, 1], confidence=.9, evidence='test')]


class BiomeTests(unittest.TestCase):
    def test_requires_provider_agreement(self):
        a = dict(biome_regions=regions())
        self.assertEqual(inferred_pairs({'A': a, 'B': {}}), [])
        pairs = inferred_pairs({'A': a, 'B': a})
        self.assertEqual(pairs[0]['biomes'], ['plains', 'river'])
        fallback = inferred_pairs({'A': a, 'B': {}}, allow_single=True)
        self.assertTrue(fallback[0]['single_provider'])

    def test_refines_bounded_boundary_without_claiming_exact_position(self):
        class Engine:
            def biome_at(self, x, y, z):
                return dict(biome='plains' if x < 64 else 'river')
        cfg = dict(x_min=0, x_max=128, z_min=0, z_max=128, y_min=60, y_max=90)
        result = search_boundaries(Engine(), [dict(biomes=['plains', 'river'])], cfg)
        self.assertFalse(result['exhaustive'])
        self.assertTrue(result['leads'])
        self.assertEqual(result['leads'][0]['status'], 'approximate boundary')
        self.assertLessEqual(abs(result['leads'][0]['x']-64), 8)

    def test_zoom_maps_boxes_back_to_original(self):
        out = BytesIO()
        Image.new('RGB', (400, 200)).save(out, 'PNG')
        original = {'A': dict(scan_regions=[dict(box=[.25, .25, .75, .75])])}
        zoomed = {'A': dict(image_kind='minecraft_view', biome_regions=[
            dict(id='plains', box=[0, 0, 1, 1], confidence=.9, evidence='test')])}
        with patch.object(core, 'analyze_providers', return_value=(zoomed, {})):
            mapped, info = core.zoom_biome_observations(out.getvalue(), original, {})
        self.assertEqual(info['status'], 'completed')
        box = mapped['A']['biome_regions'][0]['box']
        self.assertEqual(box, [.2, .2, .8, .8])


if __name__ == '__main__':
    unittest.main()

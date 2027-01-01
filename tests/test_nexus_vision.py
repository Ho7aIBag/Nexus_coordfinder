from io import BytesIO
import unittest

from PIL import Image, ImageDraw
import nexus_core as core
from nexus_vision import extract_grid, refine_faces, recover_planar_grid, propose_region_faces


def png(image):
    out = BytesIO()
    image.save(out, 'PNG')
    return out.getvalue()


class LocalVisionTests(unittest.TestCase):
    def test_region_hints_recover_faces_from_pixels(self):
        with Image.open(core.REFERENCES / 'stone.png') as source:
            tile = source.convert('RGB').resize((64, 64), Image.Resampling.NEAREST)
        image = Image.new('RGB', (216, 216), 'black')
        for z in range(3):
            for x in range(3):
                image.paste(tile.rotate(90*((x+z) % 4)), (12+x*64, 12+z*64))
        draw = ImageDraw.Draw(image)
        for v in (12, 76, 140, 204):
            draw.line((12, v, 204, v), fill='black', width=2)
            draw.line((v, 12, v, 204), fill='black', width=2)
        doc = dict(image_kind='minecraft_view', scan_regions=[
            dict(block='stone', box=[0, 0, 1, 1], confidence=.95)])
        faces, stats = propose_region_faces(png(image), {'Test': doc}, core.REFERENCES, core.TOP_TEXTURES)
        self.assertEqual(stats['matched_faces'], 9)
        grid = recover_planar_grid(png(image), {'Local': dict(blocks=faces)}, core.REFERENCES)
        self.assertEqual(len(grid['textures']), 9)

    def test_namespaced_ids_and_embedded_viewport(self):
        doc = core.parse_json('{"scan_regions":[{"block":"minecraft:stone"}],'
                              '"biomes":[{"id":"minecraft:plains"}]}')
        self.assertEqual(doc['scan_regions'][0]['block'], 'stone')
        self.assertEqual(doc['biomes'][0]['id'], 'plains')
        image = png(Image.new('RGB', (200, 100)))
        cropped, box = core.extract_embedded_view(image, {'Test': dict(
            image_kind='application_ui', embedded_view_box=[.1, .2, .9, .8])})
        self.assertEqual(box, (20, 20, 180, 80))
        self.assertEqual(Image.open(BytesIO(cropped)).size, (160, 60))
        with self.assertRaises(ValueError):
            core.extract_embedded_view(image, {
                'A': dict(image_kind='application_ui', embedded_view_box=[0, 0, .4, .4]),
                'B': dict(image_kind='application_ui', embedded_view_box=[.6, .6, 1, 1])})

    def test_snaps_loose_ui_hint_to_image_region(self):
        image = Image.new('RGB', (800, 400), (18, 24, 30))
        draw = ImageDraw.Draw(image)
        draw.rectangle((40, 100, 399, 299), fill=(140, 185, 225))
        draw.rectangle((40, 220, 399, 299), fill=(100, 140, 75))
        _, box = core.extract_embedded_view(png(image), {'Test': dict(
            image_kind='application_ui', embedded_view_box=[.04, .24, 1, .8])})
        self.assertEqual(box, (40, 100, 400, 300))

    def test_measures_aligned_texture_lattice(self):
        with Image.open(core.REFERENCES / 'stone.png') as source:
            tile = source.convert('RGB').resize((32, 32), Image.Resampling.NEAREST)
        image = Image.new('RGB', (128, 128))
        for z in range(4):
            for x in range(4):
                image.paste(tile.rotate(-90*((x+2*z) % 4)), (32*x, 32*z))
        doc = dict(image_kind='minecraft_view', perspective='top_down', screen_grid_aligned=True,
                   scan_regions=[dict(block='stone', box=[0, 0, 1, 1], confidence=.95)])
        evidence, reason = extract_grid(png(image), {'Test': doc}, core.REFERENCES, core.TOP_TEXTURES)
        self.assertIsNone(reason)
        self.assertEqual(len(evidence['textures']), 16)
        self.assertAlmostEqual(evidence['pixel_block_size'], 32)

    def test_rejects_application_preview(self):
        image = png(Image.new('RGB', (64, 64)))
        doc = dict(image_kind='application_ui', perspective='top_down', screen_grid_aligned=True)
        evidence, _ = extract_grid(image, {'Test': doc}, core.REFERENCES, core.TOP_TEXTURES)
        self.assertIsNone(evidence)

    def test_refines_approximate_face(self):
        with Image.open(core.REFERENCES / 'stone.png') as source:
            tile = source.convert('RGB').resize((64, 64), Image.Resampling.NEAREST)
        image = Image.new('RGB', (100, 100), 'black')
        image.paste(tile, (18, 18))
        row = dict(block='stone', face='top', corners=[[20, 20], [84, 20], [84, 84], [20, 84]])
        result = refine_faces(png(image), {'Test': dict(blocks=[row])}, core.REFERENCES,
                              core.TOP_TEXTURES, core.SIDE_TEXTURES)
        self.assertTrue(result['Test']['blocks'][0].get('pixel_refined'))

    def test_recovers_projected_grid_without_model_offsets(self):
        import cv2
        import numpy as np
        with Image.open(core.REFERENCES / 'stone.png') as source:
            tile = source.convert('RGB').resize((64, 64), Image.Resampling.NEAREST)
        image = Image.new('RGB', (192, 192))
        for z in range(3):
            for x in range(3):
                image.paste(tile.rotate(-90*((x+z) % 4)), (x*64, z*64))
        src = np.float32([[0, 0], [192, 0], [192, 192], [0, 192]])
        dst = np.float32([[20, 10], [230, 40], [190, 240], [35, 200]])
        matrix = cv2.getPerspectiveTransform(src, dst)
        warped = cv2.warpPerspective(np.asarray(image), matrix, (260, 260),
                                     flags=cv2.INTER_NEAREST)
        rows = []
        for z in range(3):
            for x in range(3):
                corners = np.float32([[[x*64, z*64], [(x+1)*64, z*64],
                     [(x+1)*64, (z+1)*64], [x*64, (z+1)*64]]])
                corners = cv2.perspectiveTransform(corners, matrix)[0].tolist()
                rows.append(dict(x=0, y=0, z=0, block='stone', face='top',
                                 corners=corners, confidence=.95, evidence='test face'))
        result = recover_planar_grid(png(Image.fromarray(warped)), {'Test': dict(blocks=rows)},
                                     core.REFERENCES)
        self.assertIsNotNone(result)
        self.assertEqual(len(result['textures']), 9)


if __name__ == '__main__':
    unittest.main()

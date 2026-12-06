import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from production_storyboard_visual import check_states, measure_head, measure_skin, projected_top, sample_skin
from production_storyboard_p1 import verify_evidence


class StoryboardVisualTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)

    def colors(self, name, color, dark_height=0):
        path = self.folder / name
        image = Image.new('RGB', (1920, 1080), color)
        if dark_height:
            ImageDraw.Draw(image).rectangle((0, 0, 1919, dark_height-1), fill='#152539')
        image.save(path)
        return path

    def subject(self, name, head_top, *, alpha_only=False):
        path = self.folder / name
        alpha = Image.new('L', (1920,1080))
        draw = ImageDraw.Draw(alpha)
        draw.ellipse((875,head_top,1045,head_top+170), fill=255)
        draw.rounded_rectangle((720,head_top+150,1200,head_top+640),radius=45,fill=255)
        if alpha_only:
            alpha.save(path)
        else:
            rgba = Image.new('RGB', alpha.size, '#E1E0CF')
            rgba.putalpha(alpha)
            rgba.save(path)
        return path

    def _check_skin_layer(self, layer):
        background = self.colors('skin-reference.png', '#ADC8DB')
        bar = self.folder / 'bar.png'
        overlay = Image.new('RGBA', (1920, 1080), (0, 0, 0, 0))
        ImageDraw.Draw(overlay).rectangle((400, 400, 1519, 649), fill='#93132C')
        overlay.save(bar)
        layer = {**layer, 'id': 2, 'x': 400, 'y': 400, 'w': 1120, 'h': 250}
        if layer.get('path') is True:
            layer['path'] = str(bar)
        scene = {'id': 'scene-1', 'plan': {'sample_ref': 'reference-1'}}
        base = {'id': 1, 'kind': 'image', 'source': 'full:registered', 'path': str(background)}
        context = {'sample_frames': [{'id': 'reference-1', 'mode': 'full',
                                      'path': str(background), 'second': 0}]}
        issues = []
        captured = []

        def capture(project, views, root):
            for view in views:
                canvas = Image.new('RGBA', (1920, 1080), '#ADC8DB')
                for item in view['plan']['layers'][1:]:
                    if item['kind'] == 'image' and item.get('path'):
                        with Image.open(item['path']) as picture:
                            canvas = Image.alpha_composite(canvas, picture.convert('RGBA'))
                    elif item['kind'] == 'rect':
                        ImageDraw.Draw(canvas).rectangle((400, 400, 1519, 649), fill=item['color'])
                output = root / f"{view['id']}.png"
                canvas.convert('RGB').save(output)
                view['plan']['composition_preview'] = {'path': str(output)}
                captured.append(view['plan']['layers'][1])

        report = check_states({}, [(scene, 0, [base, layer])], context, self.folder, capture, issues)
        return report['scene-1'][0], issues, captured[0], bar

    def test_registered_namebar_images_are_neutralized_without_losing_alpha(self):
        for layer in ({'kind': 'image', 'source': 'teacher_namebar:registered', 'path': True},
                      {'kind': 'image', 'source': 'namebar:registered', 'path': True},
                      {'kind': 'image', 'source': 'other:registered', 'namebar_role': 'bar', 'path': True}):
            with self.subTest(layer=layer):
                result, issues, rendered_layer, original = self._check_skin_layer(layer)
                self.assertNotEqual(rendered_layer['path'], str(original))
                with Image.open(rendered_layer['path']) as neutral:
                    self.assertEqual(neutral.getpixel((0, 0))[3], 0)
                    self.assertEqual(neutral.getpixel((500, 500))[3], 255)
                self.assertTrue(result['dark_passed'])
                self.assertTrue(result['palette_passed'])
                self.assertFalse(any(issue['code'] in {'skin_palette', 'skin_dark_area'} for issue in issues))

    def test_other_image_and_rect_packaging_still_fail_skin_checks(self):
        for layer in ({'kind': 'image', 'source': 'other:registered', 'path': True},
                      {'kind': 'rect', 'source': 'namebar:registered', 'namebar_role': 'bar', 'color': '#93132C'}):
            with self.subTest(layer=layer):
                result, issues, rendered_layer, original = self._check_skin_layer(layer)
                if layer['kind'] == 'image':
                    self.assertEqual(rendered_layer['path'], str(original))
                self.assertFalse(result['dark_passed'])
                self.assertFalse(result['palette_passed'])
                self.assertEqual({issue['code'] for issue in issues}, {'skin_palette', 'skin_dark_area'})

    def test_namebar_without_path_is_not_neutralized(self):
        result, issues, rendered_layer, _ = self._check_skin_layer(
            {'kind': 'image', 'source': 'teacher_namebar:registered'})
        self.assertNotIn('path', rendered_layer)
        self.assertTrue(result['dark_passed'])
        self.assertTrue(result['palette_passed'])
        self.assertEqual(issues, [])

    def test_sample_derived_area_allows_a_small_accent_and_blocks_a_large_fill(self):
        sample = self.colors('reference.png', '#A0BDD2', 10)
        profile = sample_skin(sample)
        self.assertGreater(profile['observed_dark_share'], 0)
        accepted = measure_skin(self.colors('thin.png','#A0BDD2',12), profile)
        rejected = measure_skin(self.colors('large.png','#A0BDD2',240), profile)
        self.assertTrue(accepted['dark_passed'])
        self.assertFalse(rejected['dark_passed'])
        self.assertGreater(rejected['dark_share'], profile['dark_limit'])

    def test_off_palette_can_block_a_light_fill_independently(self):
        profile = sample_skin(self.colors('reference.png','#ADC8DB'))
        actual = measure_skin(self.colors('unrelated.png','#B9EA8C'),profile)
        self.assertTrue(actual['dark_passed'])
        self.assertFalse(actual['palette_passed'])

    def test_checks_rendered_headroom_with_clean_source(self):
        source = self.subject('source.png',100,alpha_only=True)
        poster = self.subject('poster.png',100)
        layer = {'source_alpha':str(source),'path':str(poster),'x':0,'y':0,'w':1920,'h':1080}
        self.assertEqual(measure_head(layer,self.subject('render.png',100))['status'],'passed')
        clipped = measure_head({**layer,'y':-120},self.subject('cropped.png',-20))
        self.assertEqual(clipped['status'],'cropped')
        self.assertLess(clipped['rendered_headroom'], clipped['projection']['min_headroom'])

    def test_unframed_bottom_anchor_blocks_floating_half_body_only(self):
        source = self.subject('anchored-source.png', 100, alpha_only=True)
        poster = self.subject('anchored-poster.png', 100)
        for path in (source, poster):
            with Image.open(path) as image:
                copy = image.copy()
            ImageDraw.Draw(copy).rectangle((720, 700, 1200, 1079), fill=255 if copy.mode == 'L' else (225, 224, 207, 255))
            copy.save(path)
        narrow = self.folder / 'floating.png'
        image = Image.new('RGBA', (1920, 1080), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((928, 345, 992, 409), fill=(225, 224, 207, 255))
        draw.rectangle((870, 400, 1050, 780), fill=(225, 224, 207, 255))
        image.save(narrow)
        layer = {'source_alpha': str(source), 'path': str(poster), 'x': 600, 'y': 0, 'w': 720, 'h': 1020}
        floating = measure_head(layer, narrow)
        self.assertEqual(floating['status'], 'floating')
        self.assertEqual(floating['source_bottom'], 1079)
        self.assertEqual(floating['rendered_bottom'], 780)
        self.assertIn('讲师底边悬空截断', floating['reason'])
        self.assertEqual(measure_head({**layer, 'x': 500, 'w': 1920, 'h': 1080}, poster)['status'], 'passed')
        full_body = self.subject('full-body.png', 100, alpha_only=True)
        self.assertEqual(measure_head({**layer, 'source_alpha': str(full_body)}, narrow)['status'], 'passed')

    def test_source_top_cut_stays_blocked_after_repositioning(self):
        source = self.subject('source-cut.png',-65,alpha_only=True)
        poster = self.subject('poster-cut.png',-65)
        actual = self.subject('lowered.png',105)
        layer = {'source_alpha':str(source),'path':str(poster),'x':0,'y':105,'w':1920,'h':1080}
        result = measure_head(layer,actual)
        self.assertEqual(result['status'],'cropped')
        self.assertIn('定位前源前景',result['reason'])

    def test_poster_top_clipping_is_not_hidden_by_a_normal_composite_margin(self):
        source = self.subject('source.png',100,alpha_only=True)
        poster = self.subject('poster-cut.png',-65)
        actual = self.subject('repositioned.png',120)
        layer = {'source_alpha':str(source),'path':str(poster),'x':0,'y':120,'w':1920,'h':1080}
        result = measure_head(layer,actual)
        self.assertEqual(result['status'],'cropped')
        self.assertIn('放入预览画布时',result['reason'])

    def test_frame_curvature_is_used_for_crown_clearance(self):
        layer = {'x':400,'y':100,'w':600,'h':600,
                 'frame':{'shape':'ellipse','crop':[550,200,600,600],'stroke_width':0}}
        middle = projected_top(layer, (1920,1080), [800,260,900,275])
        upper_corner = projected_top(layer, (1920,1080), [560,260,655,275])
        self.assertGreater(upper_corner['top_edge'], middle['top_edge'])

    def test_old_automated_proof_cannot_skip_the_new_gate(self):
        with self.assertRaisesRegex(ValueError,'缺少当前的样片配色'):
            verify_evidence({'scene_checks':[], 'jump_cut_coverage':[]},self.folder,require_visual=True)

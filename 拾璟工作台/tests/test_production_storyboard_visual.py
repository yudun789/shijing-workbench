import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from production_storyboard_visual import measure_head, measure_skin, projected_top, sample_skin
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

import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from openfilm_adapter import cues, clipped_srt, page_document


class OpenFilmBridgeTests(unittest.TestCase):
    def test_boundary_clip_preserves_words_and_line_breaks(self):
        original = '1\n00:00:01,000 --> 00:00:03,000\n三次试验\n按原文保留\n\n2\n00:00:04,000 --> 00:00:06,000\n2012年\n'
        result = clipped_srt(cues(original), 2000, 5000)
        self.assertEqual(cues(result), [(0, 1000, '三次试验\n按原文保留'), (2000, 3000, '2012年')])

    def test_wrong_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            cues('1\nwrong --> stamp\n文字')

    def test_page_keeps_title_style_and_escapes_content(self):
        plan = {'scene': {'id': 'X-S03', 'title': '<script>标题</script>', 'start': 0, 'end': 36},
                'mode': 'full', 'title_theme': 'project_sample', 'title_font_size': 52,
                'sample_title': {'x': 155, 'y': 112, 'w': 620, 'h': 80, 'color': '#FFFFFF',
                                 'background': '#415673', 'radius': 18, 'align': 'left', 'weight': 720},
                'layout': {'pages': [[0]], 'image': None, 'nodes': [
                    {'id': 0, 'x': 188, 'y': 300, 'w': 600, 'h': 57.2, 'lines': ['<b>正文</b>']}],
                    'font_size': 44, 'line_height': 1.3}}
        page = page_document(plan)
        self.assertIn('font-size:52px', page)
        self.assertIn('background:#415673', page)
        self.assertIn('border-radius:18px', page)
        self.assertIn('&lt;script&gt;标题&lt;/script&gt;', page)
        self.assertIn('&lt;b&gt;正文&lt;/b&gt;', page)
        self.assertIn('id="point-0"', page)
        self.assertNotIn('<script>标题', page)
        preview = page_document({key: value for key, value in plan.items()
                                 if key not in ('sample_title', 'title_font_size')})
        self.assertIn('font-size:44px', preview)
        self.assertNotIn('background:#415673', preview)


if __name__ == '__main__':
    unittest.main()

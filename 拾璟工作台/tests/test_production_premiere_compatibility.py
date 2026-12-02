import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from measure_reference_typography import collect, measure
from production_premiere_compatibility import inspect
from production_premiere_layers import SHAPE_TEMPLATE, read_project, write_project


class PremiereCompatibilityTests(unittest.TestCase):
    def test_unknown_schema_and_bad_gzip_are_reported_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=read_project(SHAPE_TEMPLATE)
            root.set('Version','999')
            shape=Path(tmp)/'unknown.xml.gz'
            write_project(shape,root)
            project=Path(tmp)/'damaged.xml.gz'
            project.write_bytes(b'unreadable')
            report=inspect(project,shape_template=shape)

        self.assertEqual(report['status'],'blocked')
        self.assertEqual(report['host_status'],'pending_manual')
        self.assertEqual(report['templates']['native_text']['status'],'verified_offline')
        self.assertIn('999',report['templates']['native_shape']['error'])
        self.assertIn('BadGzipFile',report['templates']['project_donor']['error'])

    def test_bundled_templates_use_real_bytes(self):
        report=inspect(SHAPE_TEMPLATE)
        templates=report['templates']
        self.assertEqual([p['donor_bytes'] for p in templates['native_text']['proof']],[400,376])
        self.assertEqual([p['vertices'] for p in templates['native_shape']['proof']],[4,8,4])
        self.assertEqual(templates['presenter_mask']['proof']['vertices'],8)
        self.assertEqual(templates['project_donor']['status'],'blocked')


class TypographyMeasurementTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name)
        self.frame=self.root/'frame.png'
        image=Image.new('RGB',(60,40),'black')
        ImageDraw.Draw(image).rectangle((15,10,23,18),fill='white')
        image.save(self.frame)
        self.row={'role':'full.title','text':'任意','second':1.25,'box':[12,6,16,18],
                  'ink_rgb':[255,255,255],'tolerance':0}

    def test_missing_font_keeps_real_ink_height_and_evidence(self):
        sample=self.root/'sample.mp4'
        sample.write_bytes(b'fixture: decoding is patched')
        with patch('measure_reference_typography.probe',return_value={'duration':3}), \
                patch('measure_reference_typography._poster',return_value=self.frame):
            report=collect(sample,[self.row],self.root/'out',project='another-project',font=self.root/'absent.ttf')
        row,=report['rows']
        self.assertEqual(report['project'],'another-project')
        self.assertEqual(report['role_measurements'],{'full.title':[0]})
        self.assertEqual((row['source'],row['font_status'],row['observed_ink_height']),('video_ink_height','missing',9))
        self.assertNotIn('candidate_size',row)
        self.assertFalse(report['original_project_values_known'])
        self.assertTrue((self.root/'out'/row['image']).is_file())

    def test_clipped_ink_cannot_produce_a_candidate(self):
        row={**self.row,'box':[12,10,16,18]}
        result=measure(self.frame,row)
        self.assertEqual(result['source'],'unobserved')
        self.assertIn('裁框',result['reason'])
        self.assertNotIn('candidate_size',result)

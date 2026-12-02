import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from production_ai_proposals import refine_figure


class RefineImageTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.folder.cleanup)
        root=Path(self.folder.name)
        self.image=root/'content.png';self.image.write_bytes(b'image')
        store=SimpleNamespace(owned_path=lambda pid,path:Path(path))
        self.service=SimpleNamespace(store=store)
        self.project={'id':'abc','providers':{'image':{'prices':{'per_image':2}}}}
        self.lesson={'id':'lesson','media_library':[]}
        self.scene={'plan':{'figure_path':None}}
        self.trial={'plan':{'mode':'side','layout':{'kind':'sample_text_stack','box':{'x':100,'y':100,'w':800,'h':600}},'scene':{}}}

    @patch('production_online.provider_signature',return_value='signature')
    @patch('production_online.paid_call')
    @patch('production_media.fingerprint',return_value={'hash':'image'})
    def test_generation_places_content_image(self,_fingerprint,paid,_signature):
        paid.return_value={'path':str(self.image),'call_id':'call','source_model':'image-model'}
        result=refine_figure(self.service,{'id':'job'},self.project,self.lesson,self.scene,self.trial,
                             {'target':'figure','prompt':'绘制一张课程内容示意图'},Path(self.folder.name),lambda *a:None)
        self.assertEqual(result['call_id'],'call')
        self.assertEqual(self.trial['plan']['figure_path'],str(self.image))
        self.assertIn('image',self.trial['plan']['layout'])
        self.assertEqual(paid.call_args.args[1]['options']['max_cost'],2)

    def test_whole_page_request_is_rejected(self):
        with self.assertRaises(ValueError):
            refine_figure(self.service,{},self.project,self.lesson,self.scene,self.trial,
                          {'target':'whole_page','prompt':'生成整页画面'},Path(self.folder.name),None)


if __name__=='__main__':unittest.main()

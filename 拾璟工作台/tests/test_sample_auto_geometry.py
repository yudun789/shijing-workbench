import unittest
from production_visual_profile import adopt_sample_geometry,profile


def title(x):
    return {'box':[x,100,500,80],'color':'#112233','align':'left','weight':700,'radius':0}


class AutoGeometryTests(unittest.TestCase):
    def project(self):
        return {'shared':{'sample':{'path':'sample.mp4'}},'regions':{},'lessons':[]}

    def report(self):
        return {'source':{'path':'sample.mp4'},'generated_at':1,'frames':[
            {'mode':'full','body':[120.5,220,1600,700],'title':title(120)},
            {'mode':'side','body':[900,220,800,700],'title':title(900)}]}

    def test_valid_sample_auto_confirms_regions_and_title(self):
        p = self.project()
        p['sample_design_rules'] = self.report()
        p['sample_design_rules']['frames'][0]['body_color'] = '#264359'
        adopt_sample_geometry(p, p['sample_design_rules'])
        self.assertTrue(p['regions']['full']['confirmed'])
        self.assertEqual(p['regions']['full']['x'],120)
        self.assertTrue(p['regions']['side']['confirmed'])
        self.assertEqual(profile(p)['titles']['full']['color'],'#112233')
        regions = profile(p)['body_regions']
        self.assertEqual(regions['full'], {'color': '#264359', 'source': 'sample_estimate'})
        self.assertEqual(regions['side'], {'color': None, 'source': 'unobserved'})

    def test_only_full_title_still_confirms_available_geometry(self):
        p=self.project();r=self.report();r['frames'][1].pop('title');p['sample_design_rules']=r
        p['regions']={'side':{'x':180,'y':335,'w':830,'h':360,'confirmed':True}}
        adopt_sample_geometry(p,r)
        self.assertTrue(p['regions']['side']['confirmed'])
        self.assertIn('full',profile(p)['titles'])
        self.assertNotIn('side',profile(p)['titles'])

    def test_preserves_manual_region_when_analysis_has_no_new_box(self):
        p=self.project();r=self.report();r['frames'][1].pop('body')
        p['regions']={'side':{'x':1000,'y':200,'w':700,'h':600,'confirmed':True}};p['sample_design_rules']=r
        adopt_sample_geometry(p,r)
        self.assertEqual(p['regions']['side']['x'],1000)


if __name__=='__main__':unittest.main()

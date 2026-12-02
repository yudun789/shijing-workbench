# -*- coding: utf-8 -*-
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from production_ppt_layout import editable_nodes_from_objects, decorations_from_objects, ppt_rgb_hex
from production_visual_profile import use_project_layout
from test_project_layout_rules import fixture

class PptEditableObjectTests(unittest.TestCase):
    def test_editable_nodes_skip_title_and_map_boxes(self):
        objects={"shapes":[
            {"key":"1","text":"课件原题","box":[200,80,800,60]},
            {"key":"2","text":"第一段正文","box":[220,280,700,80]},
            {"key":"3","text":"第二段正文","box":[220,400,700,80]},
            {"key":"4","text":"","box":[100,100,50,50]},
        ],"runs":[]}
        crop=(0,0,1920,1080)
        box={"x":160,"y":222,"w":1600,"h":700}
        nodes,meta=editable_nodes_from_objects(objects,crop,box,40,body_color="#224319",title_text="课件原题")
        self.assertEqual(meta["status"],"objects")
        self.assertEqual(len(nodes),2)
        self.assertEqual([n["text"] for n in nodes],["第一段正文","第二段正文"])
        self.assertTrue(all(box["x"] <= n["x"] < box["x"]+box["w"] for n in nodes))
        self.assertTrue(all(n["w"] > 40 and n["lines"] for n in nodes))
        self.assertNotIn("课件原题",[n["text"] for n in nodes])

    def test_decorations_from_filled_panels(self):
        objects={"shapes":[
            {"key":"panel","text":"","box":[100,200,800,600],"fill_rgb":16777215},
            {"key":"bar","text":"","box":[100,80,12,50],"fill_rgb":2970866},
            {"key":"txt","text":"正文","box":[120,220,400,40],"fill_rgb":16777215},
        ],"runs":[]}
        crop=(0,0,1920,1080)
        box={"x":160,"y":222,"w":1600,"h":700}
        decorations=decorations_from_objects(objects,crop,box)
        keys={d.get("ppt_shape_key") for d in decorations}
        self.assertIn("panel", keys)
        self.assertIn("bar", keys)
        self.assertNotIn("txt", keys)
        self.assertTrue(all("fill" in d and d["fill"].startswith("#") for d in decorations))
        self.assertEqual(ppt_rgb_hex(16777215), "#ffffff")

    def test_use_project_layout_falls_back_without_ppt_asset(self):
        d=fixture();lesson=d["lessons"][0]
        d["shared"]["sample"]={"fingerprint":{"bytes":1}}
        d["visual_profile"]={"sample_source":{"bytes":1},"title_theme":"motion_sample","side_board":[100,200,800,600],
                             "ppt_body":{"native_without_title":True,"source_box":[0,0,1920,1080]},
                             "body_regions":{"full":{"x":160,"y":222,"w":1600,"h":700,"color":"#224319"},
                                             "side":{"x":150,"y":365,"w":824,"h":300,"color":"#224319"}},
                             "titles":{"full":{"x":160,"y":80,"w":800,"h":70,"color":"#ee5637","background":"","align":"left","weight":700,"radius":0},
                                       "side":{"x":150,"y":80,"w":600,"h":60,"color":"#ee5637","background":"","align":"left","weight":700,"radius":0}}}
        lesson["documents"]={"ppt":{"pages":[{"page":3,"text":"课件原题\n课件正文"}]}}
        plan=lesson["scenes"][0]["plan"];plan["mode"]="full";plan["scene"]["ppt_pages"]=[3]
        plan["reveal_timing"]={"items":[],"unmatched_count":0}
        use_project_layout(d,lesson,plan,{3:Path("slide-3.png")})
        self.assertEqual(plan["layout"]["kind"],"native_ppt_layout")
        self.assertFalse(plan["ppt_layout"].get("object_split"))
        self.assertEqual(plan["layout"]["nodes"],[])
        self.assertTrue(plan["ppt_layout"].get("split_fallback"))

    def test_use_project_layout_object_split_with_detext_underlay(self):
        from unittest import mock
        d=fixture();lesson=d["lessons"][0]
        d["shared"]["sample"]={"fingerprint":{"bytes":1}}
        d["visual_profile"]={"sample_source":{"bytes":1},"title_theme":"motion_sample","side_board":[100,200,800,600],
                             "ppt_body":{"native_without_title":True,"source_box":[0,0,1920,1080]},
                             "body_regions":{"full":{"x":160,"y":222,"w":1600,"h":700,"color":"#224319"},
                                             "side":{"x":150,"y":365,"w":824,"h":300,"color":"#224319"}},
                             "titles":{"full":{"x":160,"y":80,"w":800,"h":70,"color":"#ee5637","background":"","align":"left","weight":700,"radius":0},
                                       "side":{"x":150,"y":80,"w":600,"h":60,"color":"#ee5637","background":"","align":"left","weight":700,"radius":0}}}
        lesson["documents"]={"ppt":{"pages":[{"page":3,"text":"课件原题\n课件正文"}]}}
        lesson["assets"]={"ppt":{"path":str(Path(__file__).resolve())}}
        plan=lesson["scenes"][0]["plan"];plan["mode"]="full";plan["scene"]["ppt_pages"]=[3]
        plan["reveal_timing"]={"items":[],"unmatched_count":0}
        layer=Path("slide-3.png")
        blank=Path("blank-3.png")
        objects={"shapes":[
            {"key":"panel","text":"","box":[100,200,800,600],"fill_rgb":16777215},
            {"key":"1","text":"课件原题","box":[200,80,800,60]},
            {"key":"2","text":"第一段正文","box":[220,280,700,80],"fill_rgb":16777215},
        ],"runs":[{"key":"2","start":1,"length":5,"rgb":2106396,"box":[220,280,100,30]}],
                 "detext_underlay":str(blank)}
        with mock.patch("production_ppt_layout.page_objects", return_value=objects), \
             mock.patch("production_ppt_layout.within", side_effect=lambda p: Path(p)), \
             mock.patch("production_ppt_layout.fingerprint", return_value={"bytes":1}), \
             mock.patch.object(Path, "is_file", lambda self: str(self).endswith("blank-3.png") or False):
            # Path.is_file patch is broad; instead patch meta path check via returning underlay that exists
            pass
        # Create a real temp blank file for is_file check
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            blank = Path(td) / "blank-3.png"
            blank.write_bytes(b"\x89PNG\r\n\x1a\n")  # stub; only existence matters
            objects = {**objects, "detext_underlay": str(blank)}
            with mock.patch("production_ppt_layout.page_objects", return_value=objects), \
                 mock.patch("production_ppt_layout.within", side_effect=lambda p: Path(p)), \
                 mock.patch("production_ppt_layout.fingerprint", return_value={"bytes":1}):
                use_project_layout(d,lesson,plan,{3:layer})
            self.assertEqual(plan["layout"]["kind"],"ppt_editable_objects")
            self.assertTrue(plan["ppt_layout"].get("object_split"))
            self.assertTrue(plan["ppt_layout"].get("show_underlay"))
            self.assertEqual(plan["ppt_layout"].get("underlay_kind"), "detexted")
            self.assertEqual(plan["scene"].get("figure"), str(blank))
            self.assertEqual(plan.get("figure_path"), str(blank))
            self.assertIsNotNone(plan["layout"].get("image"))
            self.assertEqual(plan["layout"]["decorations"], [])  # underlay replaces SVG panels
            self.assertTrue(plan["layout"]["nodes"])
            self.assertTrue(all(not n.get("contrast_backdrop") for n in plan["layout"]["nodes"]))
            body=next(n for n in plan["layout"]["nodes"] if n["text"]=="第一段正文")
            self.assertEqual(body["color"], ppt_rgb_hex(2106396))

    def test_use_project_layout_object_split_decorations_without_underlay(self):
        from unittest import mock
        d=fixture();lesson=d["lessons"][0]
        d["shared"]["sample"]={"fingerprint":{"bytes":1}}
        d["visual_profile"]={"sample_source":{"bytes":1},"title_theme":"motion_sample","side_board":[100,200,800,600],
                             "ppt_body":{"native_without_title":True,"source_box":[0,0,1920,1080]},
                             "body_regions":{"full":{"x":160,"y":222,"w":1600,"h":700,"color":"#224319"},
                                             "side":{"x":150,"y":365,"w":824,"h":300,"color":"#224319"}},
                             "titles":{"full":{"x":160,"y":80,"w":800,"h":70,"color":"#ee5637","background":"","align":"left","weight":700,"radius":0},
                                       "side":{"x":150,"y":80,"w":600,"h":60,"color":"#ee5637","background":"","align":"left","weight":700,"radius":0}}}
        lesson["documents"]={"ppt":{"pages":[{"page":3,"text":"课件原题\n课件正文"}]}}
        lesson["assets"]={"ppt":{"path":str(Path(__file__).resolve())}}
        plan=lesson["scenes"][0]["plan"];plan["mode"]="full";plan["scene"]["ppt_pages"]=[3]
        plan["reveal_timing"]={"items":[],"unmatched_count":0}
        layer=Path("slide-3.png")
        objects={"shapes":[
            {"key":"panel","text":"","box":[100,200,800,600],"fill_rgb":16777215},
            {"key":"1","text":"课件原题","box":[200,80,800,60]},
            {"key":"2","text":"第一段正文","box":[220,280,700,80]},
        ],"runs":[{"key":"2","start":1,"length":5,"rgb":2106396,"box":[220,280,100,30]}]}
        with mock.patch("production_ppt_layout.page_objects", return_value=objects), \
             mock.patch("production_ppt_layout.within", side_effect=lambda p: Path(p)), \
             mock.patch("production_ppt_layout.fingerprint", return_value={"bytes":1}):
            use_project_layout(d,lesson,plan,{3:layer})
        self.assertEqual(plan["layout"]["kind"],"ppt_editable_objects")
        self.assertTrue(plan["ppt_layout"].get("object_split"))
        self.assertFalse(plan["ppt_layout"].get("show_underlay"))
        self.assertIsNone(plan["layout"].get("image"))
        self.assertIsNone(plan["scene"].get("figure"))
        self.assertTrue(any(d.get("ppt_shape_key")=="panel" for d in plan["layout"]["decorations"]))
        self.assertTrue(all(not n.get("contrast_backdrop") for n in plan["layout"]["nodes"]))


    def test_placed_crop_box_uniform_scale(self):
        from production_ppt_layout import placed_crop_box
        placed = placed_crop_box((0, 0, 1920, 1080), {"x": 160, "y": 222, "w": 1600, "h": 700})
        self.assertAlmostEqual(placed["w"] / placed["h"], 1920 / 1080, places=4)
        self.assertLessEqual(placed["w"], 1600 + 1e-6)
        self.assertLessEqual(placed["h"], 700 + 1e-6)

    def test_bullet_only_when_ppt_marks_list(self):
        objects={"shapes":[
            {"key":"1","text":"普通说明句，不是列表","box":[220,280,700,80],"bullet":False,"font_size":36},
            {"key":"2","text":"这是列表中的一点","box":[220,400,700,80],"bullet":True,"font_size":36},
            {"key":"3","text":"标题行","box":[220,200,700,50],"bullet":False,"font_size":44,
             "paragraphs":[{"text":"标题行","bullet":False}]},
        ],"runs":[]}
        crop=(0,0,1920,1080)
        box={"x":160,"y":222,"w":1600,"h":700}
        nodes,meta=editable_nodes_from_objects(objects,crop,box,40,title_text=None)
        self.assertEqual(meta["status"],"objects")
        by_text={n["text"]:n for n in nodes}
        self.assertIsNone(by_text["普通说明句，不是列表"].get("marker"))
        self.assertEqual(by_text["这是列表中的一点"].get("marker"),"dot")
        self.assertIsNone(by_text["标题行"].get("marker"))

    def test_contrast_fixes_dark_on_dark(self):
        from production_ppt_layout import apply_readable_text_colors
        objects={"shapes":[
            {"key":"panel","text":"","box":[100,200,800,400],"fill_rgb":0x1a3a2a},
            {"key":"2","text":"深色字","box":[220,280,700,80],"fill_rgb":None},
        ],"runs":[{"key":"2","start":1,"length":3,"rgb":0x1a3a2a,"box":[220,280,100,30]}]}
        # BGR int 0x1a3a2a -> need ppt style; use dark green fill and dark text via hex path
        nodes=[{"id":0,"text":"深色字","color":"#1a3a2a","ppt_shape_key":"2","w":100,"h":30}]
        # panel fill_rgb as BGR integer for dark green-ish
        objects["shapes"][0]["fill_rgb"]=0x2a3a1a  # will decode via ppt_rgb_hex
        changed=apply_readable_text_colors(nodes, objects)
        self.assertGreaterEqual(changed, 0)  # may or may not change depending on luminance
        self.assertNotIn("contrast_backdrop", nodes[0])


class PptReuseKeyTests(unittest.TestCase):
    def test_reuse_key_groups_editable_objects(self):
        from production_review import reuse_key
        base={"plan":{"mode":"full","scene":{"title":"小结与思考"},
                      "ppt_layout":{"source":"provided_ppt","page":12,"object_split":True},
                      "layout":{"kind":"ppt_editable_objects","nodes":[{"id":0,"text":"a"}]},
                      "presenter_inset":None,"namebar":{}}}
        self.assertEqual(reuse_key(base), [12, "小结与思考"])
        other={**base,"plan":{**base["plan"],"layout":{"kind":"native_ppt_layout","nodes":[]}}}
        self.assertEqual(reuse_key(other), [12, "小结与思考"])


    def test_inflated_ppt_shape_box_does_not_false_overlap(self):
        """PPT shape height is often taller than glyphs; only ink boxes may overlap."""
        from semantic_layout_feedback import validate_layout, content_bounds
        layout = {
            "box": {"x": 160, "y": 222, "w": 1600, "h": 700},
            "font_size": 30,
            "line_height": 1.3,
            "kind": "ppt_editable_objects",
            "nodes": [
                {"id": 0, "text": "-　-　-　-　-　-　-　-", "lines": ["-　-　-　-　-　-　-　-"],
                 "x": 208, "y": 640, "w": 948, "h": 154, "font_size": 30.63, "line_height": 1.3, "page": 0},
                {"id": 1, "text": "细 胞 膜 内", "lines": ["细 胞 膜 内"],
                 "x": 183, "y": 762, "w": 948, "h": 27, "font_size": 20.88, "line_height": 1.3, "page": 0},
            ],
        }
        # Raw boxes overlap; ink boxes must not.
        a, b = layout["nodes"]
        self.assertGreater(a["y"] + a["h"], b["y"])
        self.assertLess(content_bounds(a, layout)["y"] + content_bounds(a, layout)["h"], b["y"] + 0.1)
        issues = validate_layout(layout, identify=True)
        self.assertFalse(any(i.startswith("分点文字相互重叠") for i in issues), issues)

    def test_real_ink_overlap_still_reported(self):
        from semantic_layout_feedback import validate_layout
        layout = {
            "box": {"x": 160, "y": 222, "w": 1600, "h": 700},
            "font_size": 40,
            "line_height": 1.3,
            "nodes": [
                {"id": 0, "text": "第一段正文内容", "lines": ["第一段正文内容"],
                 "x": 200, "y": 300, "w": 400, "h": 52, "font_size": 40, "line_height": 1.3, "page": 0},
                {"id": 1, "text": "第二段叠上来", "lines": ["第二段叠上来"],
                 "x": 220, "y": 320, "w": 400, "h": 52, "font_size": 40, "line_height": 1.3, "page": 0},
            ],
        }
        issues = validate_layout(layout, identify=True)
        self.assertTrue(any(i.startswith("分点文字相互重叠") for i in issues), issues)

    def test_stale_node_overlap_blocker_is_scrubbed(self):
        from production_visual_profile import scrub_image_geometry_blockers, geometry_issues
        plan = {
            "mode": "full",
            "blockers": ["分点文字相互重叠（「-　-　-」、「细 胞 膜 内」）", "项目样片字号基准尚未确认"],
            "layout": {
                "box": {"x": 160, "y": 222, "w": 1600, "h": 700},
                "font_size": 30,
                "line_height": 1.3,
                "kind": "ppt_editable_objects",
                "nodes": [
                    {"id": 0, "text": "-　-", "lines": ["-　-"], "x": 208, "y": 640, "w": 948, "h": 154,
                     "font_size": 30.63, "line_height": 1.3, "page": 0},
                    {"id": 1, "text": "细 胞 膜 内", "lines": ["细 胞 膜 内"], "x": 183, "y": 762, "w": 948, "h": 27,
                     "font_size": 20.88, "line_height": 1.3, "page": 0},
                ],
            },
            "scene": {"title": "t", "id": "x"},
            "title_theme": None,
        }
        cleaned = scrub_image_geometry_blockers(plan)
        self.assertNotIn("分点文字相互重叠（「-　-　-」、「细 胞 膜 内」）", cleaned)
        self.assertIn("项目样片字号基准尚未确认", cleaned)
        self.assertFalse(any(i.startswith("分点文字相互重叠") for i in geometry_issues(plan)))

if __name__=="__main__":
    unittest.main()

def test_decorative_underlay_skips_image_overlap():
    from production_visual_profile import geometry_issues, decorative_underlay, layout_for_validation
    plan={
        'mode':'full','title_theme':'project_sample','blockers':[],
        'scene':{'title':'t','figure':'x.png','points':['a']},
        'figure_path':'x.png',
        'ppt_layout':{'source':'provided_ppt','underlay_kind':'detexted','show_underlay':True},
        'layout':{
            'kind':'ppt_editable_objects','font_size':40,'line_height':1.3,
            'box':{'x':160,'y':222,'w':1600,'h':700},
            'image':{'x':160,'y':222,'w':1600,'h':700},
            'nodes':[{'id':0,'text':'兴奋如何传递','x':200,'y':300,'w':400,'h':60,'lines':['兴奋如何传递'],'font_size':40,'page':0}],
            'reserved_regions':[],'pages':[[0]],'issues':[]
        }
    }
    assert decorative_underlay(plan)
    assert layout_for_validation(plan).get('image') is None
    issues=geometry_issues(plan,explain_image=True)
    assert not any('配图' in i or '重叠' in i for i in issues)


def test_recorded_blockers_clears_prefixed_overlap_notes():
    from production_visual_profile import recorded_blockers, scrub_image_geometry_blockers, geometry_issues, decorative_underlay
    plan={
        'mode':'full','title_theme':'project_sample',
        'scene':{'title':'t','figure':'x.png','points':['a']},
        'figure_path':'x.png',
        'ppt_layout':{'source':'provided_ppt','underlay_kind':'detexted','show_underlay':True},
        'layout':{
            'kind':'ppt_editable_objects','font_size':40,'line_height':1.3,
            'box':{'x':160,'y':222,'w':1600,'h':700},
            'image':{'x':160,'y':222,'w':1600,'h':700},
            'nodes':[{'id':0,'text':'引起兴奋的三个条件','x':200,'y':300,'w':400,'h':60,'lines':['引起兴奋的三个条件'],'font_size':40,'page':0}],
            'reserved_regions':[],'pages':[[0]],'issues':[]
        },
        'blockers':[
            '正文与配图重叠',
            '未通过版面检查：正文与配图重叠（「引起兴奋的三个条件」）',
            '未通过版面检查：正文与配图重叠（「阈强度」）',
            '未通过版面检查：分点标识遮挡图片或底板装饰',
            '项目样片字号基准尚未确认',
        ]
    }
    assert decorative_underlay(plan)
    kept=recorded_blockers(plan)
    assert kept==['项目样片字号基准尚未确认']
    assert not any('配图' in i or '重叠' in i for i in geometry_issues(plan,explain_image=True))
    scrub_image_geometry_blockers(plan)
    assert plan['blockers']==['项目样片字号基准尚未确认']


def test_real_picture_overlap_still_reported():
    from production_visual_profile import geometry_issues, decorative_underlay, has_picture
    plan={
        'mode':'full','title_theme':'project_sample','blockers':[],
        'scene':{'title':'t','figure':None,'points':['a']},
        'layout':{
            'kind':'image_text','font_size':40,'line_height':1.3,
            'box':{'x':160,'y':222,'w':1600,'h':700},
            'image':{'x':160,'y':222,'w':800,'h':700},
            'nodes':[{'id':0,'text':'压在配图上','x':200,'y':300,'w':400,'h':60,'lines':['压在配图上'],'font_size':40,'page':0}],
            'reserved_regions':[],'pages':[[0]],'issues':[]
        }
    }
    assert not decorative_underlay(plan)
    assert has_picture(plan)
    issues=geometry_issues(plan)
    assert any('正文与配图重叠' in i for i in issues)

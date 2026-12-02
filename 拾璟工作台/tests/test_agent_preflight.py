import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from production_agent_design import checked_outline
from production_preflight import review_preview


class AgentPreflightTests(unittest.TestCase):
    def test_outline_requires_first_section_at_zero_and_ordered_times(self):
        sections=[{'start':0,'title':'引入','visual_intent':'讲师出镜'},
                  {'start':18,'title':'比较','visual_intent':'全屏对照'}]
        self.assertEqual(checked_outline({'sections':sections},60),sections)
        for bad in (sections[::-1],sections[1:],sections+[sections[0]]):
            with self.assertRaises(ValueError):
                checked_outline({'sections':bad},60)

    def test_only_replaces_scene_after_rendered_replacement_is_approved(self):
        original={'id':'scene-a','plan':{'scene':{'title':'课程定位','start':8,'end':19},'collision':True}}
        replacement={'id':'scene-a-R1','plan':{'scene':{'title':'课程定位','start':8,'end':19}}}
        for approve in (False,True):
            job={}
            def inspect(service,job,project,lesson,scenes,work,progress,path_step,max_rounds):
                accepted=approve and scenes[0] is replacement
                job['review_result']={'approved':accepted,'needs_rework':not accepted,
                                      'review_rounds':max_rounds,'issues':[]}
                return scenes[:]
            with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp, patch(
                'production_design_review.review_scenes',side_effect=inspect
            ) as review,patch('production_agent_design.build',return_value=[replacement]) as build,patch(
                'production_visual_profile.geometry_issues',side_effect=lambda plan,**_:['正文与配图重叠'] if plan.get('collision') else []
            ):
                result,issues=review_preview(None,{}, {},[original],Path(tmp),lambda *a:None,job,lambda *a:None)
            self.assertEqual(review.call_count,2)
            self.assertEqual(build.call_args.kwargs['repair']['start'],8)
            self.assertEqual(result,[replacement if approve else original])
            self.assertEqual(bool(issues),not approve)

    def test_semantic_replan_runs_but_missing_verified_name_stays_pending(self):
        job={}
        named={'id':'opening','plan':{'scene':{'title':'开场','start':0,'end':8}}}
        repeated={'id':'conclusion','plan':{'scene':{'title':'体检','start':8,'end':19}}}
        improved={'id':'conclusion-R1','plan':{'scene':{'title':'试验的作用','start':8,'end':19}}}
        manual={'scene_id':'opening','action':'manual','message':'讲师姓名待核实'}
        replan={'scene_id':'conclusion','action':'replan','message':'标题与正文重复'}
        def inspect(service,job,project,lesson,scenes,work,progress,path_step,max_rounds):
            approved=scenes==[improved]
            job['review_result']={'approved':approved,'review_rounds':max_rounds,
                                  'issues':[] if approved else [manual,replan]}
            return scenes[:]
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp,patch(
            'production_design_review.review_scenes',side_effect=inspect
        ),patch('production_agent_design.build',return_value=[improved]) as build:
            result,issues=review_preview(None,{}, {},[named,repeated],Path(tmp),lambda *a:None,job,lambda *a:None)
        self.assertEqual(result,[named,improved])
        self.assertEqual(issues,['讲师姓名待核实'])
        self.assertEqual(build.call_args.kwargs['repair']['scene_id'],'conclusion')

# -*- coding: utf-8 -*-
"""Prompt is fed via stdin/file; WinError 206 is not classified as a timeout."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from local_agent import classify_failure, compact_error, fallback_message, is_command_line_too_long
from codex_agent_adapter import (
    ARGV_SOFT_LIMIT,
    WINDOWS_CMDLINE_LIMIT,
    PROMPT_FILENAME,
    build_command,
    command_line_length,
    command_line_too_long_error,
    main,
    write_prompt_file,
)


SELECTION = {'backend': 'codex', 'model': 'fixture-vision', 'reasoning_effort': 'high'}


class PromptArgvTests(unittest.TestCase):
    def test_build_command_uses_stdin_dash_and_omits_prompt(self):
        huge='X'*400_000
        command=build_command(r'C:\\codex.exe',r'C:\\out.txt',[r'C:\\frame.png'],huge,selection=SELECTION)
        self.assertEqual(command[-1],'-')
        self.assertNotIn(huge,command)
        self.assertNotIn('--',command)
        self.assertNotIn('--output-schema',command)
        joined=subprocess.list2cmdline(command)
        self.assertNotIn(huge,joined)
        self.assertLess(command_line_length(command),WINDOWS_CMDLINE_LIMIT)
        self.assertLess(command_line_length(command),ARGV_SOFT_LIMIT)

    def test_legacy_positional_prompt_is_not_treated_as_schema_path(self):
        prompt='this-is-a-prompt-not-a-schema.json'
        command=build_command('codex.exe','out.txt',[],prompt,selection=SELECTION)
        self.assertNotIn('--output-schema',command)
        self.assertNotIn(prompt,command)
        self.assertEqual(command[-1],'-')

    def test_large_review_payload_argv_stays_under_windows_limit(self):
        work=Path(tempfile.mkdtemp(prefix='prompt-argv-'))
        self.addCleanup(lambda: __import__('shutil').rmtree(work,ignore_errors=True))
        scenes=[{'id':f'J-S{i:02d}','plan':{'title':'机械量的电测量技术基础','points':['信号的中间变换、传输与记录']*20,'note':'N'*10000}} for i in range(1,41)]
        payload={'frames':[{'second':i,'path':str(work/f'sample-rule-{i:02d}.png')} for i in range(10)],
                 'rules':{'text_safe_box':'x','title_style':'y','font_hierarchy':'z','decorative_text_overlap':'a','speech_aligned_reveal':'b'},
                 'scenes':scenes,'checks':['sample_similarity','text_overflow_and_contrast','speech_reveal','asset_reuse'],'round':0}
        prompt='对照同项目样片审核。不得读取或输出在线 AI 配置及密钥。输入：'+json.dumps(payload,ensure_ascii=False)
        self.assertGreater(len(prompt),400_000)
        prompt_path=write_prompt_file(work,prompt)
        self.assertEqual(prompt_path.name,PROMPT_FILENAME)
        self.assertEqual(prompt_path.read_text(encoding='utf-8'),prompt)
        images=[
            r'D:\\codex\\codex-lvmu（SJ）\\拾璟数据\\制作项目_v1\\cbf44d5b36d3453c\\work\\ce27522d257e4087\\sample-rule-%02d.png'%i
            for i in range(10)
        ]
        command=build_command(
            r'C:\\Users\\admin\\AppData\\Local\\OpenAI\\Codex\\bin\\5449c1f0f26f1f98\\codex.exe',
            r'D:\\codex\\codex-lvmu（SJ）\\拾璟数据\\制作项目_v1\\cbf44d5b36d3453c\\work\\job\\agent-response.codex.txt',
            images,
            prompt,
            selection=SELECTION,
        )
        length=command_line_length(command)
        self.assertLess(length,WINDOWS_CMDLINE_LIMIT)
        self.assertLess(length,ARGV_SOFT_LIMIT)
        self.assertEqual(command[-1],'-')
        self.assertTrue(all(len(part)<4000 for part in command))


class StdinInvokeTests(unittest.TestCase):
    def test_main_writes_prompt_file_and_feeds_stdin(self):
        work=Path(tempfile.mkdtemp(prefix='prompt-stdin-'))
        self.addCleanup(lambda: __import__('shutil').rmtree(work,ignore_errors=True))
        marker='PROMPT_MARKER_REVIEW_STDIN_9f3c'
        payload={'frames':[],'rules':{'text_safe_box':'t','title_style':'t','font_hierarchy':'t','decorative_text_overlap':'t','speech_aligned_reveal':'t'},
                 'scenes':[{'id':'J-S01','plan':{'note':marker+'Y'*1000}}],
                 'checks':['sample_similarity'],'round':0}
        request=work/'agent-request.json'
        response=work/'agent-response.json'
        request.write_text(json.dumps({'version':1,'task':'review_design','project_id':'demo','payload':payload,'agent':SELECTION},ensure_ascii=False),encoding='utf-8')
        answer={'version':1,'task':'review_design','approved':True,'needs_rework':False}

        def fake_run(command,cwd=None,stdin=None,capture_output=None,timeout=None,check=None):
            self.assertIsNotNone(stdin)
            self.assertIsNot(stdin,subprocess.DEVNULL)
            data=stdin.read()
            self.assertIn(marker.encode('utf-8'),data)
            self.assertEqual(command[-1],'-')
            self.assertNotIn('--output-schema',command)
            output=command[command.index('-o')+1]
            Path(output).write_text(json.dumps(answer,ensure_ascii=False),encoding='utf-8')
            return subprocess.CompletedProcess(command,0,b'',b'')

        with patch('codex_agent_adapter.find_codex',return_value=r'C:\\codex.exe'), \
             patch('codex_agent_adapter.cli_version',return_value='codex-cli 0.167.0-alpha.3.2'), \
             patch('codex_agent_adapter.check_available'), \
             patch('codex_agent_adapter.subprocess.run',side_effect=fake_run) as run:
            main(str(request),str(response))
        run.assert_called_once()
        written=(work/PROMPT_FILENAME).read_text(encoding='utf-8')
        self.assertIn(marker,written)
        result=json.loads(response.read_text(encoding='utf-8'))
        self.assertTrue(result['approved'])
        self.assertEqual(result['backend'],'codex')


class CommandLineFailureClassificationTests(unittest.TestCase):
    def test_winerror_206_is_not_timeout(self):
        exc=FileNotFoundError(206,'文件名或扩展名太长。')
        exc.winerror=206
        self.assertTrue(is_command_line_too_long(exc))
        self.assertEqual(classify_failure(exc),'command_line_too_long')
        self.assertNotEqual(classify_failure(exc),'timeout_without_salvage')
        self.assertIn('WinError 206',compact_error(exc))
        self.assertNotIn('超时且未能抢救',fallback_message('design',classify_failure(exc)))
        self.assertIn('命令行过长',fallback_message('design',classify_failure(exc)))

    def test_traceback_containing_adapter_timeout_and_winerror_206_is_not_timeout(self):
        detail=(
            'Traceback (most recent call last):\\n'
            '  File "codex_agent_adapter.py", line 304, in main\\n'
            '    result=subprocess.run(command,cwd=str(work),stdin=subprocess.DEVNULL,'
            'capture_output=True,timeout=ADAPTER_TIMEOUT,check=False)\\n'
            'FileNotFoundError: [WinError 206] 文件名或扩展名太长。'
        )
        exc=RuntimeError('Agent did not produce a valid response file: '+detail)
        self.assertEqual(classify_failure(exc),'command_line_too_long')
        self.assertIn('命令行过长',fallback_message('design',classify_failure(exc)))

    def test_real_timeout_still_classified_as_timeout(self):
        exc=RuntimeError('Codex CLI timed out after 360 seconds, no salvageable answer')
        self.assertEqual(classify_failure(exc),'timeout_without_salvage')
        self.assertEqual(classify_failure(subprocess.TimeoutExpired(cmd=['codex'],timeout=360)),'timeout_without_salvage')

    def test_missing_cli_still_classified_as_cli_missing(self):
        exc=FileNotFoundError(2,'The system cannot find the file specified.')
        exc.winerror=2
        self.assertEqual(classify_failure(RuntimeError('Codex CLI unavailable')),'cli_missing')
        self.assertEqual(classify_failure(exc),'cli_missing')

    def test_command_line_too_long_error_message_is_classified(self):
        self.assertEqual(classify_failure(command_line_too_long_error(length=400000)),'command_line_too_long')


if __name__=='__main__':
    unittest.main()

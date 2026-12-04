"""Fault injection for workspace and local tool boundaries."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

import core
from production_media import fingerprint
from production_revision_memory import memory_path, sync
from production_store import ProjectStore


class WorkspaceFoundationTests(unittest.TestCase):
    def test_tools_root_priority_and_missing_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '工具').mkdir()
            sibling = root / 'sibling' / '工具'
            sibling.mkdir(parents=True)
            with patch.object(core, 'ROOT', root), patch.dict(os.environ, {'SHIJING_TOOLS_DIR': str(sibling)}):
                self.assertEqual(core.resolve_tools_root(), sibling.resolve())
            with patch.object(core, 'ROOT', root), patch.dict(os.environ, {'SHIJING_TOOLS_DIR': str(root / 'missing')}):
                with self.assertRaisesRegex(ValueError, 'SHIJING_TOOLS_DIR'):
                    core.resolve_tools_root()
            with patch.object(core, 'ROOT', root), patch.dict(os.environ, {'SHIJING_TOOLS_DIR': ''}):
                self.assertEqual(core.resolve_tools_root(), (root / '工具').resolve())

    def test_media_and_font_missing_configuration_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = str(Path(tmp) / 'missing')
            with patch.dict(os.environ, {'SHIJING_MEDIA_BIN': missing, 'SHIJING_FONT_PATH': missing}):
                with self.assertRaisesRegex(ValueError, 'SHIJING_MEDIA_BIN'):
                    core.resolve_media_bin()
                with self.assertRaisesRegex(ValueError, 'SHIJING_FONT_PATH'):
                    core.resolve_font_path()

    def test_media_and_font_configured_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            font = root / 'font.ttf'
            font.write_bytes(b'fixture')
            with patch.dict(os.environ, {'SHIJING_MEDIA_BIN': str(root), 'SHIJING_FONT_PATH': str(font)}):
                self.assertEqual(core.resolve_media_bin(), root.resolve())
                self.assertEqual(core.resolve_font_path(), font.resolve())

    def test_within_allows_existing_tools_but_not_parent_or_explicit_boundary(self):
        font = core.TOOLS_ROOT / 'PR文字工程字体/ShijingCourseSC-Body.ttf'
        self.assertTrue(core.TOOLS_ROOT.is_dir(), '本机工具目录缺失，无法验证工具边界')
        self.assertEqual(core.within(font), font.resolve())
        outside = core.ROOT.parent / '拾璟数据/foo.txt'
        with self.assertRaisesRegex(ValueError, '文件必须位于本项目目录内'):
            core.within(outside)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, '文件必须位于本项目目录内'):
                core.within(font, Path(tmp))

    def test_tool_path_not_allowed_when_tool_root_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            root.mkdir()
            tools = Path(tmp) / 'missing-tools'
            with patch.object(core, 'ROOT', root), patch.object(core, 'TOOLS_ROOT', tools):
                with self.assertRaisesRegex(ValueError, '文件必须位于本项目目录内'):
                    core.within(tools / 'font.ttf')

    def test_external_typography_sample_keeps_media_boundary(self):
        from measure_reference_typography import collect
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / 'sample.mp4'
            sample.write_bytes(b'external sample fixture')
            frame = root / 'frame.png'
            image = Image.new('RGB', (60, 40), 'black')
            ImageDraw.Draw(image).rectangle((15, 10, 23, 18), fill='white')
            image.save(frame)
            row = {'role':'full.title', 'text':'任意', 'second':1.25, 'box':[12,6,16,18],
                   'ink_rgb':[255,255,255], 'tolerance':0}
            with patch('measure_reference_typography.probe', return_value={'duration':3}), \
                 patch('measure_reference_typography._poster', return_value=frame):
                report = collect(sample, [row], root / 'output')
            self.assertEqual(report['sample']['path'], str(sample.resolve()))
            self.assertEqual(report['sample']['bytes'], sample.stat().st_size)
            self.assertTrue((root / 'output' / '字号候选与测量依据.json').is_file())
            with self.assertRaisesRegex(ValueError, '文件必须位于本项目目录内'):
                fingerprint(sample)

    def test_external_typography_sample_real_media_tools(self):
        from measure_reference_typography import collect
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / 'sample.mp4'
            command=[core.MEDIA_BIN / 'ffmpeg.exe', '-v', 'error', '-f', 'lavfi', '-i',
                     'color=c=black:s=60x40:r=2:d=2', '-vf',
                     'drawbox=x=15:y=10:w=9:h=9:color=white:t=fill', '-y', sample]
            subprocess.run([str(arg) for arg in command],check=True,capture_output=True,timeout=30)
            row={'role':'full.title', 'text':'任意', 'second':0.5, 'box':[12,6,16,18],
                 'ink_rgb':[255,255,255], 'tolerance':5}
            report=collect(sample,[row],root/'output')
            self.assertEqual(report['sample']['path'],str(sample.resolve()))
            self.assertTrue((root/'output'/'字号候选与测量依据.json').is_file())
            with self.assertRaisesRegex(ValueError, '文件必须位于本项目目录内'):
                fingerprint(sample)

    def test_revision_memory_stays_inside_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / 'store'
            store = ProjectStore(directory)
            self.assertEqual(memory_path(store), directory / '制作修改复盘.md')
            self.assertEqual(sync(store), directory / '制作修改复盘.md')
            self.assertTrue((directory / '制作修改复盘.md').is_file())
            self.assertFalse((directory.parent / '制作修改复盘.md').exists())

    def test_premiere_missing_mcp_without_checkpoint_still_fails(self):
        from production_premiere import produce
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, '^本机 Premiere MCP 尚未安装$'):
                produce(None, {}, {}, Path(tmp), lambda *_: None)


if __name__ == '__main__':
    unittest.main()

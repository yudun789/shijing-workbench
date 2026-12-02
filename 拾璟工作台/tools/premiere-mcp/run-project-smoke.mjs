// Exercises the Premiere MCP backend against a fresh synthetic test project.
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { setTimeout as delay } from 'node:timers/promises';
import { Client } from './setup/payload/app/node_modules/@modelcontextprotocol/sdk/dist/esm/client/index.js';
import { StdioClientTransport } from './setup/payload/app/node_modules/@modelcontextprotocol/sdk/dist/esm/client/stdio.js';

const root = path.dirname(fileURLToPath(import.meta.url));
const fixtureName = process.argv[2] ?? '';
if (!/^pr-test-[a-z0-9_]+$/i.test(fixtureName)) throw new Error('Provide a synthetic pr-test folder name.');
const fixture = await fs.realpath(path.join(root, fixtureName));
if (path.dirname(fixture) !== await fs.realpath(root)) throw new Error('Test folder is outside the MCP workspace.');
const media = ['camera-1.mp4', 'camera-2.mp4', 'side-plate.png', 'slide-diagram.png'];
for (const name of media) await fs.access(path.join(fixture, name));
const resume = process.argv[3];
if (resume && !/^run-[a-z0-9]+$/i.test(resume)) throw new Error('Invalid test run folder.');
const output = resume ? await fs.realpath(path.join(fixture, resume)) : await fs.mkdtemp(path.join(fixture, 'run-'));
if (path.dirname(output) !== fixture) throw new Error('Test run is outside the fixture.');
const project = path.join(output, 'Shijing_Premiere_Test.prproj');
const movie = path.join(output, 'Shijing_Premiere_Test.mp4');
const preset = 'C:\\Program Files\\Adobe\\Adobe Premiere Pro 2026\\Settings\\SequencePresets\\Legacy\\ARRI\\1080p\\ARRI 1080p 30fps.sqpreset';
const exportPreset = 'C:\\Program Files\\Adobe\\Adobe Premiere Pro 2026\\CEP\\extensions\\com.adobe.frameio.v4\\assets\\epr\\Match Source - Adaptive High Bitrate.epr';
const ffprobe = path.resolve(root, '../../../工具/ffmpeg-portable/ffmpeg-9.0.2-essentials_build/bin/ffprobe.exe');
const probeFile = promisify(execFile);
const config = JSON.parse(await fs.readFile(path.join(root, 'mcp-config-snippet.json'), 'utf8')).mcpServers['premiere-pro'];
const transport = new StdioClientTransport({ ...config, stderr: 'pipe', env: { ...config.env, PPMCP_PROFILE: 'full' } });
transport.stderr?.on('data', () => {});
const client = new Client({ name: 'shijing-premiere-smoke', version: '1.0.0' });
const result = { project, movie, steps: [], editable_text: 'pending', passed: false };
const ticks = seconds => String(BigInt(seconds) * 254016000000n);

async function call(name, args = {}, timeout = 30000) {
  await delay(360);
  const reply = await client.callTool({ name, arguments: args }, undefined, { timeout });
  if (reply.isError) {
    const code = reply.content[0]?.text?.match(/\[([A-Z_]+)\]/)?.[1] ?? 'TOOL_ERROR';
    throw new Error(`${name}: ${code}`);
  }
  const json = reply.content.find(item => item.type === 'text' && item.text.startsWith('```json\n'));
  if (!json) throw new Error(`${name}: no structured result`);
  return JSON.parse(json.text.slice(8, -3));
}

async function assertProject() {
  const active = await call('project_get_active');
  const activePath = typeof active.path === 'string' && active.path.startsWith('file:')
    ? fileURLToPath(active.path) : active.path;
  const expected = await fs.realpath(project);
  const resolved = typeof activePath === 'string' && path.isAbsolute(activePath)
    ? await fs.realpath(activePath).catch(() => '') : '';
  const drivePath = value => value.replace(/^\\\\\?\\(?=[a-z]:\\)/i, '').toLowerCase();
  if (drivePath(resolved) !== drivePath(expected)) {
    throw new Error(`Active project did not match the test file (path available: ${Boolean(activePath)}, name matches: ${active.name === path.basename(project, '.prproj')}).`);
  }
  return active;
}

try {
  await client.connect(transport, { timeout: 15000 });
  const status = await call('app_get_connection_status');
  if (!status.pluginConnected) throw new Error('Premiere panel is not connected.');
  if (!resume) {
    await call('project_create', { path: project });
    // The host may briefly retain its previous active-project pointer after creation.
    await delay(2000);
  }
  const active = await assertProject();
  if (active.sequenceCount !== 0 || (await call('project_list_items')).length !== 0) {
    throw new Error('Test project already has content. Start a fresh test run.');
  }
  result.steps.push('project_created');
  const imported = await call('project_import_media', { paths: media.map(name => path.join(fixture, name)) });
  const items = await call('project_list_items');
  const ids = Object.fromEntries(items.filter(item => media.includes(item.name)).map(item => [item.name, item.id]));
  if (!imported.imported || media.some(name => !ids[name])) throw new Error('Test media import was incomplete.');
  result.steps.push('media_imported');

  const sequence = await call('sequence_create', { name: 'Shijing 1080p30 Test', presetPath: preset });
  const sequenceId = sequence.sequenceId;
  if (sequence.videoTrackCount < 3 || sequence.audioTrackCount < 1) throw new Error('Test sequence needs at least three video tracks and one audio track.');
  await call('sequence_set_active', { sequenceId });
  const timeline = (trackIndex, trackType = 'video') => ({ sequenceId, trackType, trackIndex });
  const video = index => timeline(index);
  const place = (name, index, seconds) => call('clip_overwrite', {
    ...video(index), projectItemId: ids[name], atTicks: ticks(seconds), fallbackCreateSequence: false,
  });
  await place(media[0], 0, 0);
  await place(media[1], 0, 15);
  const cuts = await call('clip_list', video(0));
  const sound = await call('clip_list', timeline(0, 'audio'));
  if (cuts.length !== 2 || cuts[0].endTicks !== ticks(15) || cuts[1].startTicks !== ticks(15)
      || cuts[1].endTicks !== ticks(30)) throw new Error('Timeline did not preserve the 15 second cut.');
  if (sound.length !== 2) throw new Error('Audio clips were not placed with footage.');
  result.steps.push('cut_and_audio_verified');
  await call('marker_add', { sequenceId, name: '剪辑接点', atTicks: ticks(15) });
  await place(media[2], 1, 0);
  const plate = (await call('clip_list', video(1)))[0];
  if (!plate || BigInt(plate.endTicks) > BigInt(ticks(15))) throw new Error('Side plate exceeds its test section.');
  const diagramTrack = sequence.videoTrackCount >= 4 ? 2 : 1;
  await place(media[3], diagramTrack, 15);
  const overlays = await call('clip_list', video(diagramTrack));
  if (!overlays.some(clip => clip.startTicks === ticks(15) && BigInt(clip.endTicks) <= BigInt(ticks(30)))) {
    throw new Error('Diagram placement was not verified.');
  }
  result.steps.push('overlay_clips_verified');

  if (status.legacyBridgeConnected) {
    const title = '排版验证\n可编辑中文';
    const edit = await call('text_write_editable', { sequenceId, trackIndex: sequence.videoTrackCount - 1, atTicks: ticks(2), text: title });
    result.editable_text = edit.editable ? 'written' : 'write_failed';
  } else result.editable_text = 'text_bridge_disconnected';
  await assertProject();
  await call('project_save');
  if (!(await fs.stat(project)).size) throw new Error('Premiere project file is empty.');
  result.steps.push('project_saved');
  await call('project_close');
  await call('project_open', { path: project });
  await assertProject();
  const reopened = (await call('sequence_list')).find(item => item.name === sequence.name);
  if (!reopened) throw new Error('Test sequence was missing after reopen.');
  const reopenedCuts = await call('clip_list', { ...video(0), sequenceId: reopened.sequenceId });
  if (reopenedCuts.length !== 2 || reopenedCuts[1].startTicks !== ticks(15)) throw new Error('Cut did not survive project reopen.');
  result.steps.push('project_reopened');
  await call('sequence_set_active', { sequenceId: reopened.sequenceId });
  if (result.editable_text === 'written') {
    const readback = await call('text_get_content_legacy', { trackIndex: sequence.videoTrackCount - 1, clipIndex: 0 });
    const content = JSON.stringify(readback);
    result.editable_text = content.includes('排版验证') && content.includes('可编辑中文')
      ? 'verified_after_reopen' : 'reopen_readback_failed';
  }
  await call('export_sequence', { sequenceId: reopened.sequenceId, outputPath: movie, presetPath: exportPreset }, 120000);
  const probe = await probeFile(ffprobe, ['-v', 'error', '-show_streams', '-show_format', '-of', 'json', movie], { timeout: 15000, windowsHide: true });
  const exported = JSON.parse(probe.stdout);
  const picture = exported.streams.find(stream => stream.codec_type === 'video');
  const audio = exported.streams.find(stream => stream.codec_type === 'audio');
  const duration = Number(exported.format.duration);
  if (picture?.codec_name !== 'h264' || picture.width !== 1920 || picture.height !== 1080
      || picture.r_frame_rate !== '30/1' || audio?.codec_name !== 'aac'
      || !Number.isFinite(duration) || Math.abs(duration - 30) > 0.05) {
    throw new Error('Export did not match 30 seconds of 1080p30 H.264 video with AAC audio.');
  }
  result.steps.push('mp4_verified');
  result.passed = result.editable_text === 'verified_after_reopen';
} catch (error) {
  result.error = error.message;
} finally {
  await client.close().catch(() => {});
  await fs.writeFile(path.join(output, 'result.json'), JSON.stringify(result, null, 2) + '\n', 'utf8');
  console.log(JSON.stringify(result, null, 2));
}
process.exitCode = result.passed ? 0 : 1;

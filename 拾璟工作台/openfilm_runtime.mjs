// Isolated compatibility host. The OpenFilm package remains unmodified.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { basename, dirname, join, resolve, relative, isAbsolute } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const trial = join(root, '拾璟数据', 'openfilm试接');
const tool = join(root, '工具', 'openfilm-0.2.6');
const pkg = join(tool, 'node_modules', 'openfilm');
const project = process.env.OPENFILM_TRIAL_PROJECT ? resolve(process.env.OPENFILM_TRIAL_PROJECT) : join(trial, 'projects', '汽车实验学_46秒技术试接');
const inside = relative(join(trial, 'projects'), project);
if (!inside || inside.startsWith('..') || isAbsolute(inside)) throw Error('试接项目必须位于独立项目目录内');
const outputName = process.env.OPENFILM_TRIAL_OUTPUT || '技术试接_1080p30';
if (!/^[\p{L}\p{N}_-]+$/u.test(outputName)) throw Error('输出名称无效');
process.env.OPENFILM_HOME = join(trial, 'runtime');
process.env.OPENFILM_LIBRARY = join(trial, 'projects');
process.env.OPENFILM_EXPORTS = join(trial, 'exports');
process.env.OPENFILM_STUDIO_PORT = '18745';
process.env.OPENFILM_NO_BROWSER = '1';
process.env.OPENFILM_NO_UPDATE_CHECK = '1';
process.env.PATH = join(root, '工具', 'ffmpeg-portable', 'ffmpeg-9.0.2-essentials_build', 'bin') + ';' + process.env.PATH;
mkdirSync(join(trial, 'runtime'), { recursive: true });
mkdirSync(join(trial, 'exports'), { recursive: true });
const browserModule = pathToFileURL(join(root, '拾璟工作台/openfilm_browser.mjs')).href;
process.env.NODE_OPTIONS = `${process.env.NODE_OPTIONS || ''} --import ${browserModule}`.trim();
const { browserState } = await import(browserModule);
const moduleOf = (name) => import(pathToFileURL(join(pkg, name)));
const mode = process.argv[2] || 'studio';
if (mode === 'register') {
  const { openProject } = await moduleOf('studio/server/projects.mjs');
  const p = await openProject(project, { create: false });
  const original = JSON.parse(readFileSync(join(trial, 'runtime/editor-entry.json'), 'utf8'));
  const url = new URL(original.url);
  url.searchParams.set('to', `/projects/${p.id}`);
  const entry = { project: p, url: url.href, browser: 'installed-Chrome-compatibility-host' };
  writeFileSync(join(project, '编辑器入口.json'), JSON.stringify(entry, null, 2));
  console.log(JSON.stringify({ status: 'registered', project_id: p.id }));
} else if (mode === 'studio') {
  const { startStudio } = await moduleOf('studio/server/server.mjs');
  const { openInStudio } = await moduleOf('studio/client.mjs');
  const studio = await startStudio({ port: 18745, advertise: true, openBrowser: () => {}, stays: true });
  const opened = await openInStudio(process.env.OPENFILM_TRIAL_PROJECT ? project : null, { fallback: 0, now: false });
  writeFileSync(join(trial, 'runtime', 'editor-entry.json'), JSON.stringify({ ...opened, browser: 'installed-Chrome-compatibility-host' }, null, 2));
  console.log(JSON.stringify({ status: 'ready', port: 18745, project_id: opened.project?.id ?? null, browser: 'installed-Chrome-compatibility-host' }));
  process.on('SIGINT', async () => { await studio.close(); process.exit(0); });
} else if (mode === 'look') {
  const { look } = await moduleOf('src/look.mjs');
  const result = await look([project, ...(process.argv[3] ? [process.argv[3]] : [])], { offline: true });
  writeFileSync(join(project, 'look-result.json'), JSON.stringify({ ...result, blockedNetwork: browserState.blockedNetwork }, null, 2));
  console.log(JSON.stringify(result));
  if (!result.ok) process.exitCode = 1;
} else if (mode === 'render') {
  const { render } = await moduleOf('src/render.mjs');
  const out = join(trial, 'exports', `${outputName}.mp4`);
  const started = Date.now();
  let last = -150;
  const result = await render([project], { out, fps: 30, workers: 2, onProgress: (p) => {
    const n = typeof p === 'number' ? p : p?.frame;
    if (n !== undefined && n - last >= 150) { console.log('PROGRESS', n); last = n; }
  } });
  writeFileSync(join(project, 'render-result.json'), JSON.stringify({ ...result, seconds: (Date.now() - started) / 1000, blockedNetwork: browserState.blockedNetwork, browser: 'installed-Chrome-compatibility-host' }, null, 2));
  console.log(JSON.stringify(result));
} else if (mode === 'export-nle') {
  const { createExports } = await moduleOf('studio/server/exports.mjs');
  const entry = JSON.parse(readFileSync(join(trial, 'runtime/editor-entry.json'), 'utf8'));
  let finish;
  const done = new Promise((resolve) => { finish = resolve; });
  let previous = '';
  const exports = createExports({ onChange(job) {
    const state = `${job.status}/${job.phase}`;
    if (state !== previous) { console.log('EXPORT', state); previous = state; }
    if (['done', 'failed', 'cancelled'].includes(job.status)) finish(job);
  } });
  const format = 'xml';
  exports.start(entry.project, { kind: 'nle', format, fps: 30, media: 'link', audio: 'clips', alpha: 'png' });
  const job = await done;
  if (job.status === 'done') {
    for (const file of job.outputs) if (file.endsWith('.srt')) {
      // Keep the user's line breaks, character limit and no-space rule. Studio's default serializer inserts spaces.
      writeFileSync(file, readFileSync(join(project, '技术试接.srt')));
    }
    job.subtitle_format_source = 'approved_clipped_srt_not_default_studio_serializer';
  }
  writeFileSync(join(trial, `export-${format}-result.json`), JSON.stringify({ ...job, blockedNetwork: browserState.blockedNetwork }, null, 2));
  console.log(JSON.stringify(job));
  if (job.status !== 'done') process.exitCode = 1;
} else throw Error('unknown local trial operation');

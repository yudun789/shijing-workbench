// Shared by the local host and OpenFilm's own render subprocesses.
import { existsSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const { chromium } = await import(pathToFileURL(join(root, '工具/openfilm-0.2.6/node_modules/playwright-core/index.mjs')));
export const browserState = { blockedNetwork: 0 };
const chrome = join(process.env.ProgramFiles || 'C:/Program Files', 'Google/Chrome/Application/chrome.exe');
if (!existsSync(chrome)) throw Error('本轮兼容试验需要本机Chrome');
const originalLaunch = chromium.launch.bind(chromium);
chromium.launch = async (options = {}) => {
  const browser = await originalLaunch({ ...options, executablePath: chrome, channel: undefined });
  const originalContext = browser.newContext.bind(browser);
  browser.newContext = async (options = {}) => {
    const context = await originalContext(options);
    await context.route('**/*', (route) => {
      const url = new URL(route.request().url());
      if (['data:', 'blob:', 'file:'].includes(url.protocol) || ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)) return route.continue();
      browserState.blockedNetwork++;
      return route.abort('blockedbyclient');
    });
    return context;
  };
  return browser;
};

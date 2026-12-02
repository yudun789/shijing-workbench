// Read-only PPMCP handshake. Never opens, edits, saves, or exports a project.
import { Client } from './setup/payload/app/node_modules/@modelcontextprotocol/sdk/dist/esm/client/index.js';
import { StdioClientTransport } from './setup/payload/app/node_modules/@modelcontextprotocol/sdk/dist/esm/client/stdio.js';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import fs from 'node:fs/promises';

const root = path.dirname(fileURLToPath(import.meta.url));
const payload = path.join(root, 'setup', 'payload');
const runtime = path.join(root, 'runtime');
await fs.mkdir(runtime, { recursive: true });
const transport = new StdioClientTransport({
  command: path.join(payload, 'node', 'node.exe'),
  args: [path.join(payload, 'app', 'server', 'dist', 'index.js')],
  cwd: path.join(payload, 'app'),
  stderr: 'pipe',
  env: {
    ...process.env,
    PPMCP_PROFILE: 'standard',
    PPMCP_TOKEN_FILE: path.join(runtime, 'relay-token'),
    PPMCP_PLUGIN_DIR: path.join(payload, 'app', 'plugin'),
  },
});
// Upstream diagnostic output is discarded; never copy tokens or raw responses
// to the workbench logs. The report below contains only allowlisted fields.
transport.stderr?.on('data', () => {});
const client = new Client({ name: 'shijing-premiere-readiness', version: '1.0.0' });
const report = {
  checked_at: new Date().toISOString(),
  server_version: null,
  mcp_handshake: false,
  bridge_connected: false,
  premiere_plugin_connected: false,
  editable_text_bridge_connected: false,
  pr_project_tested: false,
  mp4_export_tested: false,
};
const inventoryRequested = process.argv.includes('--inventory');
async function available(name) {
  const response = await client.callTool({name, arguments:{kind:'video'}}, undefined, {timeout:12000});
  if (response.isError) throw new Error('CATALOG_UNAVAILABLE');
  const block = response.content.find(item => item.type === 'text' && item.text.startsWith('```json\n'));
  const rows = block ? JSON.parse(block.text.slice(8,-3)) : response.structuredContent;
  if (!Array.isArray(rows) || !rows.length || rows.some(row => typeof row.matchName !== 'string' || !row.matchName))
    throw new Error('CATALOG_INCOMPLETE');
  return {complete:true, names:rows.map(row => row.matchName)};
}
try {
  await client.connect(transport, { timeout: 15000 });
  report.mcp_handshake = true;
  report.server_version = client.getServerVersion()?.version || null;
  const listed = await client.listTools({}, { timeout: 15000 });
  report.tool_count = listed.tools.length;
  const result = await client.callTool({ name: 'app_get_connection_status', arguments: {} }, undefined, { timeout: 20000 });
  if (result.isError) throw new Error('CONNECTION_STATUS_FAILED');
  const block = result.content.find(item => item.type === 'text' && item.text.startsWith('```json\n'));
  if (!block) throw new Error('STATUS_FORMAT_INVALID');
  const status = JSON.parse(block.text.slice(8, -3));
  report.bridge_connected = true;
  report.premiere_plugin_connected = status.pluginConnected === true;
  report.editable_text_bridge_connected = status.legacyBridgeConnected === true;
  if (inventoryRequested && report.premiere_plugin_connected) {
    report.catalogs = {};
    for (const [kind, name] of [['layer','effect_list_available'],['transition','transition_list_available']]) {
      try { report.catalogs[kind] = await available(name); }
      catch { report.catalogs[kind] = {complete:false, reason:'Premiere 未提供完整的可用项目录'}; }
    }
  }
  report.status = report.premiere_plugin_connected ? 'plugin_connected' : 'waiting_for_premiere_plugin';
} catch (error) {
  report.status = 'connection_failed';
  report.error = ['CONNECTION_STATUS_FAILED', 'STATUS_FORMAT_INVALID'].includes(error.message)
    ? error.message : 'MCP_START_OR_CONNECTION_FAILED';
} finally {
  await client.close().catch(() => {});
  if (!inventoryRequested) await fs.writeFile(path.join(runtime, 'connection-status.json'), JSON.stringify(report, null, 2) + '\n', 'utf8');
  console.log(JSON.stringify(report, null, 2));
}
process.exitCode = report.bridge_connected ? 0 : 1;

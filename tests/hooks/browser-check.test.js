import test from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { mkdtemp, rm, readFile, stat } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { discoverBrowser, parseArgs } from '../../scripts/browser_check.mjs';

const root = fileURLToPath(new URL('../..', import.meta.url));
const cli = join(root, 'scripts', 'browser_check.mjs');
const binary = discoverBrowser();

test('parsing CLI y discovery de navegador', () => {
  assert.equal(parseArgs(['inspect', 'https://example.com', '--wait-ms', '5']).waitms, '5');
  assert.equal(parseArgs(['screenshot', 'x.html', '--out', 'x.png', '--full-page']).fullPage, true);
  assert.equal(parseArgs(['screenshot', 'x.html', '--viewport', '375x812']).viewport, '375x812');
  assert.throws(() => parseArgs(['screenshot', 'x.html', '--viewport', 'celular']), /375x812/);
  assert.equal(discoverBrowser({ BROWSER_CHECK_BIN: 'missing-browser' }, 'linux'), null);
});

test('help funciona sin navegador', () => {
  const result = spawnSync(process.execPath, [cli, '--help'], { encoding: 'utf8' });
  assert.equal(result.status, 0);
  assert.match(result.stdout, /inspect\|flow\|screenshot/);
});

const server = createServer((req, res) => {
  res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
  res.end(`<!doctype html><html><head><title>Demo Browser</title></head><body>
    <form id="form"><label for="nombre">Nombre</label><input id="nombre"><button type="submit">Enviar</button></form>
    <p id="resultado"></p><button role="tab" id="tab2" aria-selected="false">Tab 2</button><p id="panel">Panel 1 activo</p>
    <script>console.error('error intencional');document.querySelector('#form').addEventListener('submit',e=>{e.preventDefault();document.querySelector('#resultado').textContent='Hola, '+document.querySelector('#nombre').value});document.querySelector('#tab2').onclick=()=>{document.querySelector('#panel').textContent='Panel 2 activo';document.querySelector('#tab2').setAttribute('aria-selected','true')}</script>
  </body></html>`);
});

let baseUrl;
let temp;
await new Promise((resolve, reject) => server.listen(0, '127.0.0.1', resolve).once('error', reject));
baseUrl = `http://127.0.0.1:${server.address().port}/`;
temp = await mkdtemp(join(tmpdir(), 'browser-check-test-'));

function browserTest(name, fn) {
  test(name, { skip: binary ? false : 'No hay Chrome/Edge instalado en este entorno' }, async (t) => {
    if (Number(process.versions.node.split('.')[0]) < 22 || typeof WebSocket === 'undefined') return t.skip('Se requiere Node.js >= 22 con WebSocket global');
    await fn();
  });
}
async function invoke(args) {
  const result = await new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [cli, ...args, '--browser-bin', binary], { stdio: ['ignore', 'pipe', 'pipe'] });
    let stdout = '';
    let stderr = '';
    child.stdout.setEncoding('utf8').on('data', (chunk) => { stdout += chunk; });
    child.stderr.setEncoding('utf8').on('data', (chunk) => { stderr += chunk; });
    child.once('error', reject);
    child.once('close', (status) => resolve({ status, stdout, stderr }));
    setTimeout(() => child.kill(), 30000).unref();
  });
  assert.equal(result.status, 0, result.stderr);
  assert.ok(result.stdout.length < 1500 || !args.includes('inspect'), 'inspect debe ser compacto');
  return JSON.parse(result.stdout);
}

browserTest('inspect detecta controles, error y payload compacto', async () => {
  const result = await invoke(['inspect', baseUrl, '--wait-ms', '50']);
  assert.equal(result.title, 'Demo Browser');
  assert.ok(result.interactive.some((item) => item.name === 'Enviar'));
  assert.ok(result.interactive.some((item) => item.name === 'Tab 2'));
  assert.ok(result.consoleErrors.some((item) => item.text.includes('error intencional')));
  assert.ok(JSON.stringify(result).length < 1500);
});

browserTest('flow llena formulario, activa tab y captura consola', async () => {
  const steps = JSON.stringify([
    { action: 'fill', selector: '#nombre', value: 'Alex' },
    { action: 'click', selector: 'button[type=submit]' },
    { action: 'text', selector: '#resultado', as: 'form' },
    { action: 'click', selector: '#tab2' },
    { action: 'text', selector: '#panel', as: 'tab' },
  ]);
  const result = await invoke(['flow', baseUrl, '--steps', steps]);
  assert.equal(result.outputs.form, 'Hola, Alex');
  assert.equal(result.outputs.tab, 'Panel 2 activo');
  assert.ok(result.consoleErrors.some((item) => item.text.includes('error intencional')));
});

browserTest('screenshot guarda PNG y no imprime base64', async () => {
  const output = join(temp, 'page.png');
  const result = await invoke(['screenshot', baseUrl, '--out', output]);
  assert.ok(result.bytes > 0);
  assert.match(result.sha256, /^[a-f0-9]{64}$/);
  assert.equal((await readFile(output)).subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
});

browserTest('--out-json escribe evidencia JSON válida', async () => {
  const output = join(temp, 'evidence.json');
  const result = await invoke(['inspect', baseUrl, '--out-json', output]);
  assert.equal(JSON.parse(await readFile(output, 'utf8')).title, result.title);
  assert.ok((await stat(output)).size > 0);
});

test('cierra recursos temporales', async () => {
  await new Promise((resolve) => server.close(resolve));
  await rm(temp, { recursive: true, force: true });
});

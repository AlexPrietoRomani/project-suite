#!/usr/bin/env node
/** Inspector CDP compacto sin dependencias externas. */
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { delimiter, dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';

const ROLES = new Set(['button', 'link', 'textbox', 'searchbox', 'combobox', 'checkbox', 'radio', 'tab', 'menuitem', 'switch', 'slider', 'spinbutton']);

export function parseArgs(argv) {
  const [command, target, ...rest] = argv;
  const options = { command, target, waitMs: 250, fullPage: false };
  for (let i = 0; i < rest.length; i += 1) {
    const arg = rest[i];
    if (arg === '--help' || arg === '-h') options.help = true;
    else if (arg === '--full-page') options.fullPage = true;
    else if (['--browser-bin', '--steps', '--steps-file', '--out', '--out-json', '--wait-ms', '--viewport'].includes(arg)) {
      if (!rest[i + 1]) throw new Error(`Falta valor para ${arg}`);
      if (arg === '--viewport' && !/^\d{2,4}x\d{2,4}$/.test(rest[i + 1])) throw new Error('--viewport va como 375x812');
      options[arg.slice(2).replaceAll('-', '')] = rest[++i];
    } else throw new Error(`Opción desconocida: ${arg}`);
  }
  return options;
}

export function discoverBrowser(env = process.env, platform = process.platform) {
  if (env.BROWSER_CHECK_BIN) return existsSync(env.BROWSER_CHECK_BIN) ? env.BROWSER_CHECK_BIN : null;
  const candidates = platform === 'win32'
    ? ['C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe', 'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe', 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe', 'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe']
    : ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge', ...['google-chrome', 'chromium', 'chromium-browser', 'microsoft-edge']];
  for (const candidate of candidates) {
    if (candidate.includes('/') || candidate.includes('\\')) { if (existsSync(candidate)) return candidate; continue; }
    for (const dir of (env.PATH || '').split(delimiter)) {
      const path = join(dir, candidate + (platform === 'win32' ? '.exe' : ''));
      if (existsSync(path)) return path;
    }
  }
  return null;
}

function cdpConnection(ws) {
  let id = 0;
  const pending = new Map();
  const events = new Map();
  ws.addEventListener('message', ({ data }) => {
    const message = JSON.parse(String(data));
    if (message.id && pending.has(message.id)) {
      const item = pending.get(message.id); pending.delete(message.id);
      message.error ? item.reject(new Error(message.error.message)) : item.resolve(message.result || {});
    } else if (message.method) for (const fn of events.get(message.method) || []) fn(message.params || {});
  });
  ws.addEventListener('close', () => { for (const item of pending.values()) item.reject(new Error('CDP WebSocket cerrado')); });
  return {
    send(method, params = {}) {
      const requestId = ++id;
      return new Promise((resolvePromise, reject) => {
        pending.set(requestId, { resolve: resolvePromise, reject });
        ws.send(JSON.stringify({ id: requestId, method, params }));
        setTimeout(() => { if (pending.has(requestId)) { pending.delete(requestId); reject(new Error(`Timeout CDP: ${method}`)); } }, 15000).unref?.();
      });
    },
    on(method, fn) { events.set(method, [...(events.get(method) || []), fn]); },
  };
}

const sleep = (ms) => new Promise((resolvePromise) => setTimeout(resolvePromise, ms));
async function freePort() {
  const server = createServer();
  await new Promise((resolvePromise, reject) => server.listen(0, '127.0.0.1', resolvePromise).once('error', reject));
  const port = server.address().port;
  await new Promise((resolvePromise) => server.close(resolvePromise));
  return port;
}
function pageUrl(target) {
  return /^https?:\/\//i.test(target) ? target : pathToFileURL(resolve(target)).href;
}
async function fetchJson(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(`HTTP ${response.status} al conectar con Chrome`);
  return response.json();
}

async function withPage(options, callback) {
  if (typeof WebSocket === 'undefined') throw new Error('Este comando requiere Node.js >= 22 con WebSocket global.');
  const binary = options.browserbin || discoverBrowser();
  if (!binary) throw new Error('No se encontró Chrome/Edge. Define BROWSER_CHECK_BIN o usa --browser-bin <path>.');
  const port = await freePort();
  const profile = await mkdtemp(join(tmpdir(), 'project-suite-browser-'));
  let child;
  let ws;
  try {
    child = spawn(binary, ['--headless=new', `--remote-debugging-port=${port}`, '--no-first-run', '--no-default-browser-check', '--disable-gpu', `--user-data-dir=${profile}`, 'about:blank'], { stdio: 'ignore', windowsHide: true });
    const started = Date.now();
    let version;
    while (!version && Date.now() - started < 10000) {
      if (child.exitCode !== null) throw new Error(`El navegador terminó con código ${child.exitCode}`);
      try { version = await fetchJson(`http://127.0.0.1:${port}/json/version`); } catch { await sleep(100); }
    }
    if (!version) throw new Error('El navegador no inició el endpoint CDP.');
    const target = await fetchJson(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' });
    ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolvePromise, reject) => { ws.addEventListener('open', resolvePromise, { once: true }); ws.addEventListener('error', reject, { once: true }); });
    const cdp = cdpConnection(ws);
    const consoleErrors = [];
    const exceptions = [];
    cdp.on('Runtime.consoleAPICalled', (event) => {
      if (!['error', 'warning'].includes(event.type)) return;
      const args = (event.args || []).map((arg) => arg.value ?? arg.description ?? '').join(' ');
      if (/favicon\.ico.*404|404.*favicon\.ico/i.test(args)) return;
      consoleErrors.push({ type: event.type, text: args.slice(0, 500) });
    });
    cdp.on('Runtime.exceptionThrown', (event) => exceptions.push({ text: (event.exceptionDetails?.text || 'Exception').slice(0, 500) }));
    await cdp.send('Page.enable'); await cdp.send('Runtime.enable');
    try { await cdp.send('Accessibility.enable'); } catch { /* Versiones Chromium antiguas exponen AX sin enable. */ }
    if (options.viewport) {
      const [width, height] = options.viewport.split('x').map(Number);
      await cdp.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 768 });
    }
    const loaded = new Promise((resolvePromise) => cdp.on('Page.loadEventFired', resolvePromise));
    await cdp.send('Page.navigate', { url: pageUrl(options.target) });
    await Promise.race([loaded, sleep(10000)]);
    await sleep(Math.max(0, Number(options.waitms ?? 250)));
    const result = await callback(cdp, consoleErrors, exceptions);
    return result;
  } finally {
    if (ws && ws.readyState < WebSocket.CLOSING) { try { ws.close(); } catch { /* best effort */ } }
    if (child && child.exitCode === null) {
      child.kill();
      await Promise.race([new Promise((resolvePromise) => child.once('exit', resolvePromise)), sleep(2000)]);
      if (child.exitCode === null) child.kill('SIGKILL');
    }
    await rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 }).catch(() => {});
  }
}

async function evaluate(cdp, expression) {
  const result = await cdp.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
  return result.result?.value;
}
async function run(options) {
  if (options.help || options.command === 'help') return { help: 'browser_check.mjs <inspect|flow|screenshot> <url-o-html> [opciones]' };
  if (!['inspect', 'flow', 'screenshot'].includes(options.command) || !options.target) throw new Error('Uso: browser_check.mjs <inspect|flow|screenshot> <url-o-ruta-html> [opciones]');
  const started = Date.now();
  return withPage(options, async (cdp, consoleErrors, exceptions) => {
    if (options.command === 'inspect') {
      const [title, tree] = await Promise.all([evaluate(cdp, 'document.title'), cdp.send('Accessibility.getFullAXTree')]);
      const interactive = (tree.nodes || []).filter((node) => ROLES.has(node.role?.value) && String(node.name?.value || '').trim()).map((node) => ({ role: node.role.value, name: String(node.name.value).trim() }));
      return { url: pageUrl(options.target), title, interactiveCount: interactive.length, interactive, consoleErrors, exceptions, wallMs: Date.now() - started };
    }
    if (options.command === 'flow') {
      let steps;
      if (options.stepsfile) steps = JSON.parse(await (await import('node:fs/promises')).readFile(options.stepsfile, 'utf8'));
      else if (options.steps) steps = JSON.parse(options.steps);
      else throw new Error('flow requiere --steps <json> o --steps-file <path>.');
      if (!Array.isArray(steps)) throw new Error('--steps debe ser un array JSON.');
      const outputs = {};
      for (const step of steps) {
        if (step.action === 'wait') { await sleep(Math.max(0, Number(step.ms) || 0)); continue; }
        let expr;
        if (step.action === 'eval') expr = step.expr;
        else if (step.action === 'fill') expr = `(()=>{const e=document.querySelector(${JSON.stringify(step.selector)});if(!e)throw Error('Selector no encontrado');e.value=${JSON.stringify(step.value)};e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));return true})()`;
        else if (step.action === 'click') expr = `(()=>{const e=document.querySelector(${JSON.stringify(step.selector)});if(!e)throw Error('Selector no encontrado');e.click();return true})()`;
        else if (step.action === 'text') expr = `(()=>{const e=document.querySelector(${JSON.stringify(step.selector)});if(!e)throw Error('Selector no encontrado');return e.textContent.trim()})()`;
        else throw new Error(`Acción no soportada: ${step.action}`);
        const value = await evaluate(cdp, expr);
        if (step.as) outputs[step.as] = value;
      }
      return { url: pageUrl(options.target), outputs, consoleErrors, exceptions, wallMs: Date.now() - started };
    }
    if (!options.out) throw new Error('screenshot requiere --out <ruta.png>.');
    const metrics = await cdp.send('Page.getLayoutMetrics');
    const params = { format: 'png', captureBeyondViewport: Boolean(options.fullPage) };
    if (options.fullPage) params.clip = { x: 0, y: 0, width: metrics.contentSize.width, height: metrics.contentSize.height, scale: 1 };
    const shot = await cdp.send('Page.captureScreenshot', params);
    const png = Buffer.from(shot.data, 'base64');
    await mkdir(dirname(resolve(options.out)), { recursive: true });
    await writeFile(resolve(options.out), png);
    return { url: pageUrl(options.target), outPath: resolve(options.out), bytes: png.length, sha256: createHash('sha256').update(png).digest('hex'), consoleErrors, wallMs: Date.now() - started };
  });
}

async function main() {
  try {
    const argv = process.argv.slice(2);
    const options = argv.length === 1 && ['--help', '-h', 'help'].includes(argv[0])
      ? { help: true }
      : parseArgs(argv);
    const result = await run(options);
    const json = JSON.stringify(result);
    if (options.outjson) await writeFile(resolve(options.outjson), `${json}\n`, 'utf8');
    process.stdout.write(`${json}\n`);
  } catch (error) {
    process.stderr.write(`${error.message}\n`);
    process.exitCode = 1;
  }
}
if (process.argv[1] && resolve(process.argv[1]) === resolve(fileURLToPath(import.meta.url))) main();

const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');
const { refreshDocsViewer, runPostEditLint } = require('../../hooks/project-suite-guardrails');

function repo(page) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'visor-'));
  for (const dir of ['.project-suite', 'docs', 'scripts']) fs.mkdirSync(path.join(root, dir));
  if (page) fs.writeFileSync(path.join(root, 'docs', 'index.html'), page);
  return root;
}
const OURS = '<!doctype html>\n<!-- generado por render_docs.py -->';

function fakeLaunch(calls, says = '') {
  return (bin, args, options) => {
    fs.writeSync(options.stdio[2], says);
    const call = { bin, args, options, unref: false };
    calls.push(call);
    return Object.assign(new EventEmitter(), { unref() { call.unref = true; } });
  };
}

test('solo se lanza donde el repo ya tiene el visor', () => {
  const calls = [];
  refreshDocsViewer(repo(), {}, fakeLaunch(calls));
  refreshDocsViewer(repo('<h1>otra pagina</h1>'), {}, fakeLaunch(calls));
  refreshDocsViewer(repo('<!-- hecha a mano, no con render_docs.py -->'), {}, fakeLaunch(calls));
  assert.equal(calls.length, 0);
  refreshDocsViewer(repo(OURS), {}, fakeLaunch(calls));
  assert.equal(calls.length, 1);
  assert.ok(calls[0].args.includes('--fondo') && calls[0].unref && calls[0].options.detached);
});

test('en Windows usa pythonw, que no abre consola', { skip: process.platform !== 'win32' }, () => {
  const root = repo(OURS);
  const calls = [];
  const venv = path.join(root, '.venv', 'Scripts');
  const launched = (pythonBin) => {
    refreshDocsViewer(root, { pythonBin }, fakeLaunch(calls));
    return calls.at(-1).bin;
  };
  const relative = path.join('.venv', 'Scripts', 'python.exe');
  assert.equal(launched('python'), 'pythonw.exe');
  assert.equal(launched(relative), relative); // sin pythonw al lado se usa el que hay
  fs.mkdirSync(venv, { recursive: true });
  fs.writeFileSync(path.join(venv, 'pythonw.exe'), '');
  assert.equal(launched(relative), path.join('.venv', 'Scripts', 'pythonw.exe'));
  assert.equal(launched(path.join(venv, 'python')), path.join(venv, 'pythonw.exe'));
});

test('con un entorno virtual real no hay consola y termina aunque el hook ya haya salido', { skip: process.platform !== 'win32' }, async () => {
  const root = repo(OURS);
  assert.equal(spawnSync('python', ['-m', 'venv', '--without-pip', path.join(root, '.venv')]).status, 0);
  const done = path.join(root, 'listo');
  fs.writeFileSync(path.join(root, 'scripts', 'render_docs.py'),
    'import ctypes, os, time\ntime.sleep(2)\n' +
    `with open(${JSON.stringify(`${done}.tmp`)}, "w") as f: f.write(str(ctypes.windll.kernel32.GetConsoleCP()))\n` +
    `os.replace(${JSON.stringify(`${done}.tmp`)}, ${JSON.stringify(done)})\n`);
  const guardrails = require.resolve('../../hooks/project-suite-guardrails');
  const hook = spawnSync(process.execPath, ['-e',
    `require(${JSON.stringify(guardrails)}).refreshDocsViewer(${JSON.stringify(root)}, { pythonBin: ".venv/Scripts/python.exe" })`]);
  assert.equal(hook.status, 0);
  assert.equal(fs.existsSync(done), false); // el hook salió antes
  for (let i = 0; i < 100 && !fs.existsSync(done); i += 1) await new Promise((ok) => setTimeout(ok, 200));
  assert.equal(fs.readFileSync(done, 'utf8'), '0'); // 0: el proceso no tiene consola
});

test('el fallo de la vez anterior se cuenta una vez', () => {
  const root = repo(OURS);
  const calls = [];
  refreshDocsViewer(root, {}, fakeLaunch(calls, 'Traceback\nPermissionError: ocupado\n'));
  assert.throws(() => fs.fstatSync(calls[0].options.stdio[2])); // no se queda abierto
  assert.equal(refreshDocsViewer(root, {}, fakeLaunch(calls)), 'PermissionError: ocupado');
  assert.equal(refreshDocsViewer(root, {}, fakeLaunch(calls)), '');
});

test('editar un .md no espera a que el visor termine', async () => {
  const root = repo(OURS);
  const done = path.join(root, 'listo');
  fs.writeFileSync(path.join(root, 'scripts', 'render_docs.py'),
    `import time\ntime.sleep(3)\nopen(${JSON.stringify(done)}, "w").close()\n`);
  const file = path.join(root, 'docs', 'nota.md');
  fs.writeFileSync(file, '# Nota\n');
  assert.equal(runPostEditLint(root, file, { hooks: {} }).ok, true);
  assert.equal(fs.existsSync(done), false);
  for (let i = 0; i < 100 && !fs.existsSync(done); i += 1) await new Promise((ok) => setTimeout(ok, 200));
  assert.equal(fs.existsSync(done), true);
});

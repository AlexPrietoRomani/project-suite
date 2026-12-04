// project-suite — tests for hooks/project-suite-guardrails.js
//
// checkSpecWriteGuard, runPostEditLint and evaluateStopGate are shared by the
// Claude Code hooks, the Antigravity hook and the OpenCode plugin, so they are
// tested once here against real temp repos.

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const {
  checkSpecWriteGuard,
  runPostEditLint,
  evaluateStopGate,
} = require('../../hooks/project-suite-guardrails');

function mkRepo({ plan = true } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ps-guardrails-'));
  fs.mkdirSync(path.join(dir, '.git'));
  if (plan) {
    fs.mkdirSync(path.join(dir, 'docs', 'plan'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'docs', 'plan', 'plan_maestro.md'), '# plan\n');
  }
  return dir;
}

function withEmptyPath(fn) {
  const saved = process.env.PATH;
  process.env.PATH = '';
  try {
    return fn();
  } finally {
    process.env.PATH = saved;
  }
}

// ---------------------------------------------------------------------------
// checkSpecWriteGuard
// ---------------------------------------------------------------------------

test('checkSpecWriteGuard blocks the three protected specs (relative and absolute paths)', () => {
  const repo = mkRepo();
  for (const spec of [
    'docs/description_proyecto.md',
    'docs/architecture/architecture.md',
    'docs/db/diseno_db.md',
  ]) {
    const relative = checkSpecWriteGuard(repo, spec, {});
    assert.equal(relative.allowed, false, `${spec} debe bloquearse (relativa)`);
    assert.match(relative.reason, /Spec protegida/);

    const absolute = checkSpecWriteGuard(repo, path.join(repo, spec), {});
    assert.equal(absolute.allowed, false, `${spec} debe bloquearse (absoluta)`);
  }
});

test('checkSpecWriteGuard allows every other file', () => {
  const repo = mkRepo();
  assert.deepEqual(checkSpecWriteGuard(repo, 'docs/ejecucion.md', {}), { allowed: true });
  assert.deepEqual(checkSpecWriteGuard(repo, path.join(repo, 'src', 'app.py'), {}), { allowed: true });
  assert.deepEqual(checkSpecWriteGuard(repo, null, {}), { allowed: true });
});

test('checkSpecWriteGuard is bypassed by PROJECT_SUITE_ALLOW_SPEC_EDIT=1 and protectSpecs=false', () => {
  const repo = mkRepo();
  const spec = 'docs/architecture/architecture.md';
  assert.equal(
    checkSpecWriteGuard(repo, spec, {}, { PROJECT_SUITE_ALLOW_SPEC_EDIT: '1' }).allowed,
    true
  );
  assert.equal(
    checkSpecWriteGuard(repo, spec, { hooks: { protectSpecs: false } }).allowed,
    true
  );
});

test('checkSpecWriteGuard does nothing before planning exists or outside project-suite', () => {
  const noPlan = mkRepo({ plan: false });
  assert.equal(checkSpecWriteGuard(noPlan, 'docs/architecture/architecture.md', {}).allowed, true);

  const orphan = mkRepo({ plan: false });
  fs.mkdirSync(path.join(orphan, 'docs', 'architecture'), { recursive: true });
  assert.equal(checkSpecWriteGuard(orphan, 'docs/architecture/architecture.md', {}).allowed, true);
});

// ---------------------------------------------------------------------------
// runPostEditLint
// ---------------------------------------------------------------------------

test('runPostEditLint skips when hooks are absent, disabled, the file is missing or not linted', () => {
  const repo = mkRepo();
  const file = path.join(repo, 'app.py');
  fs.writeFileSync(file, 'print(1)\n');

  assert.deepEqual(runPostEditLint(repo, file, {}), { ok: true, skipped: true });
  assert.deepEqual(
    runPostEditLint(repo, file, { hooks: { postEditLint: false } }),
    { ok: true, skipped: true }
  );
  assert.deepEqual(
    runPostEditLint(repo, path.join(repo, 'missing.py'), { hooks: {} }),
    { ok: true, skipped: true }
  );
  assert.deepEqual(runPostEditLint(repo, path.join(repo, 'notes.txt'), { hooks: {} }), {
    ok: true,
    skipped: true,
  });
});

test('runPostEditLint degrades silently when ruff is not installed', () => {
  const repo = mkRepo();
  const file = path.join(repo, 'app.py');
  fs.writeFileSync(file, 'print(1)\n');

  const result = withEmptyPath(() => runPostEditLint(repo, file, { hooks: {} }));
  assert.deepEqual(result, { ok: true, skipped: true });
});

test('runPostEditLint only runs clippy for .rs files when Cargo.toml exists', () => {
  const repo = mkRepo();
  const file = path.join(repo, 'lib.rs');
  fs.writeFileSync(file, 'fn main() {}\n');

  const noCargo = withEmptyPath(() => runPostEditLint(repo, file, { hooks: {} }));
  assert.deepEqual(noCargo, { ok: true, skipped: true });

  fs.writeFileSync(path.join(repo, 'Cargo.toml'), '[package]\nname = "x"\n');
  const withCargo = withEmptyPath(() => runPostEditLint(repo, file, { hooks: {} }));
  assert.deepEqual(withCargo, { ok: true, skipped: true });
});

// ---------------------------------------------------------------------------
// evaluateStopGate
// ---------------------------------------------------------------------------

function mkBoard(repo, exitCode) {
  fs.mkdirSync(path.join(repo, 'scripts'), { recursive: true });
  // The gate only runs `<pythonBin> scripts/tablero.py --verificar`; pointing
  // pythonBin at node lets the test control the exit code deterministically.
  fs.writeFileSync(path.join(repo, 'scripts', 'tablero.py'), `process.exit(${exitCode});\n`);
  return { pythonBin: process.execPath, hooks: { stopGate: 'warn' } };
}

test('evaluateStopGate allows outside project-suite, when off, or on a continuation', () => {
  const orphan = mkRepo({ plan: false });
  assert.deepEqual(evaluateStopGate(orphan, {}), { action: 'allow' });

  const repo = mkRepo();
  assert.deepEqual(evaluateStopGate(repo, { hooks: { stopGate: 'off' } }), { action: 'allow' });
  assert.deepEqual(evaluateStopGate(repo, { hooks: { stopGate: 'block' } }, true), { action: 'allow' });
});

test('evaluateStopGate allows when the board is up to date', () => {
  const repo = mkRepo();
  const config = mkBoard(repo, 0);
  assert.deepEqual(evaluateStopGate(repo, config), { action: 'allow' });
});

test('evaluateStopGate warns or blocks when tablero --verificar fails', () => {
  const repo = mkRepo();
  const config = mkBoard(repo, 1);

  const warned = evaluateStopGate(repo, config);
  assert.equal(warned.action, 'warn');
  assert.match(warned.reason, /tablero\.py --verificar/);

  const blocked = evaluateStopGate(repo, { ...config, hooks: { stopGate: 'block' } });
  assert.equal(blocked.action, 'block');
  assert.match(blocked.reason, /tablero\.py --verificar/);
});

test('evaluateStopGate reports architecture drift when render_arch_html.py --check fails', () => {
  const repo = mkRepo();
  fs.mkdirSync(path.join(repo, 'scripts'), { recursive: true });
  fs.writeFileSync(path.join(repo, 'scripts', 'render_arch_html.py'), 'process.exit(1);\n');
  fs.mkdirSync(path.join(repo, 'docs', 'architecture'), { recursive: true });
  fs.writeFileSync(path.join(repo, 'docs', 'architecture', 'architecture.md'), '# arch\n');
  fs.writeFileSync(path.join(repo, 'docs', 'architecture', 'architecture.html'), '<html></html>');

  const result = evaluateStopGate(repo, {
    pythonBin: process.execPath,
    hooks: { stopGate: 'warn' },
  });
  assert.equal(result.action, 'warn');
  assert.match(result.reason, /architecture\.html/);
});

test('evaluateStopGate degrades silently when the python binary is missing', () => {
  const repo = mkRepo();
  fs.mkdirSync(path.join(repo, 'scripts'), { recursive: true });
  fs.writeFileSync(path.join(repo, 'scripts', 'tablero.py'), 'print(1)\n');

  const result = evaluateStopGate(repo, {
    pythonBin: 'project-suite-no-such-python',
    hooks: { stopGate: 'block' },
  });
  assert.deepEqual(result, { action: 'allow' });
});

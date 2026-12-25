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
const { spawnSync } = require('child_process');

const {
  checkSpecWriteGuard,
  runPostEditLint,
  runPostEditGraphSync,
  evaluateStopGate,
  resolvePythonBin,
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
// runPostEditGraphSync
// ---------------------------------------------------------------------------

function mkRepoWithDb() {
  const repo = mkRepo();
  fs.mkdirSync(path.join(repo, '.project-suite'), { recursive: true });
  fs.writeFileSync(path.join(repo, '.project-suite', 'codegraph.db'), '');
  return repo;
}

function captureStderr(fn) {
  const original = process.stderr.write;
  let text = '';
  process.stderr.write = (chunk) => { text += chunk; return true; };
  try {
    return [fn(), text];
  } finally {
    process.stderr.write = original;
  }
}

test('runPostEditGraphSync skips without .project-suite/codegraph.db and spawns nothing', () => {
  const repo = mkRepo();
  const file = path.join(repo, 'app.py');
  fs.writeFileSync(file, 'print(1)\n');
  let called = false;
  const result = runPostEditGraphSync(repo, file, {}, () => { called = true; });
  assert.deepEqual(result, { ok: true, skipped: true });
  assert.equal(called, false);
});

test('runPostEditGraphSync warns on stderr and never throws when the command fails', () => {
  const repo = mkRepoWithDb();
  const file = path.join(repo, 'app.py');
  fs.writeFileSync(file, 'print(1)\n');
  const failing = () => ({ status: 1, stdout: '', stderr: 'boom' });

  const [result, errText] = captureStderr(() => runPostEditGraphSync(repo, file, {}, failing));
  assert.equal(result.ok, false);
  assert.equal(result.skipped, false);
  assert.match(result.error, /boom/);
  assert.match(errText, /runPostEditGraphSync fallo/);

  const [thrownResult] = captureStderr(() =>
    runPostEditGraphSync(repo, file, {}, () => { throw new Error('spawn exploded'); }));
  assert.equal(thrownResult.ok, false);
  assert.match(thrownResult.error, /spawn exploded/);
});

test('runPostEditGraphSync skips unsupported extensions even with the db present', () => {
  const repo = mkRepoWithDb();
  const file = path.join(repo, 'README.md');
  fs.writeFileSync(file, '# x\n');
  let called = false;
  const result = runPostEditGraphSync(repo, file, {}, () => { called = true; });
  assert.deepEqual(result, { ok: true, skipped: true });
  assert.equal(called, false);
});

test('runPostEditGraphSync invokes code_graph.py index --root/--file for a .py file', () => {
  const repo = mkRepoWithDb();
  const file = path.join(repo, 'app.py');
  fs.writeFileSync(file, 'print(1)\n');
  const calls = [];
  const runner = (bin, args, opts) => { calls.push([bin, args, opts]); return { status: 0, stdout: '', stderr: '' }; };

  const result = runPostEditGraphSync(repo, file, { pythonBin: 'py-stub' }, runner);
  assert.deepEqual(result, { ok: true, skipped: false });
  assert.equal(calls.length, 1);
  const [bin, args, opts] = calls[0];
  assert.equal(bin, 'py-stub');
  assert.match(args[0].replace(/\\/g, '/'), /scripts\/code_graph\.py$/);
  assert.deepEqual(args.slice(1), ['index', '--root', repo, '--file', file]);
  assert.equal(opts.cwd, repo);
  assert.equal(opts.timeout, 5000);
  assert.equal(opts.env.PYTHONUTF8, '1');
});

test('runPostEditLint triggers graph sync and a graph failure never breaks the lint result', () => {
  const repo = mkRepoWithDb();
  const file = path.join(repo, 'app.js'); // sin linter propio: el lint hace skip
  fs.writeFileSync(file, 'console.log(1);\n');
  const calls = [];
  const okRunner = (...a) => { calls.push(a); return { status: 0, stdout: '', stderr: '' }; };

  assert.deepEqual(runPostEditLint(repo, file, { hooks: {} }, okRunner), { ok: true, skipped: true });
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0][1].slice(1), ['index', '--root', repo, '--file', file]);

  const failRunner = () => ({ status: 2, stdout: '', stderr: 'nope' });
  const [result, errText] = captureStderr(() =>
    runPostEditLint(repo, file, { hooks: {} }, failRunner));
  assert.deepEqual(result, { ok: true, skipped: true });
  assert.match(errText, /runPostEditGraphSync fallo/);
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

test('evaluateStopGate says it could not check when the python binary is missing, and never blocks for it', () => {
  const repo = mkRepo();
  fs.mkdirSync(path.join(repo, 'scripts'), { recursive: true });
  fs.writeFileSync(path.join(repo, 'scripts', 'tablero.py'), 'print(1)\n');

  const result = evaluateStopGate(repo, {
    pythonBin: 'project-suite-no-such-python',
    hooks: { stopGate: 'block' },
  });
  assert.equal(result.action, 'warn');
  assert.match(result.reason, /No se pudo comprobar/);
});

function runClaudeHook(name, payload, env = {}) {
  const result = spawnSync(process.execPath, [path.resolve(__dirname, '..', '..', 'hooks', name)], {
    input: JSON.stringify(payload),
    encoding: 'utf8',
    env: { ...process.env, PROJECT_SUITE_ALLOW_SPEC_EDIT: '', CLAUDE_PROJECT_DIR: '', ...env },
  });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout ? JSON.parse(result.stdout) : {};
}

test('spec guard: an approved change opens a permit that expires', () => {
  const repo = mkRepo();
  const spec = path.join(repo, 'docs', 'architecture', 'architecture.md');
  const permit = path.join(repo, '.project-suite', 'permiso-specs');
  assert.match(checkSpecWriteGuard(repo, spec, {}, {}).reason, /permiso-specs/);
  fs.mkdirSync(path.dirname(permit), { recursive: true });
  fs.writeFileSync(permit, '');
  assert.equal(checkSpecWriteGuard(repo, spec, {}, {}).allowed, false, 'sin motivo no hay permiso');
  fs.writeFileSync(permit, 'Fase 3 aprobada\n');
  assert.equal(checkSpecWriteGuard(repo, spec, {}, {}).allowed, true);
  const old = new Date(Date.now() - 3 * 60 * 60 * 1000);
  fs.utimesSync(permit, old, old);
  assert.equal(checkSpecWriteGuard(repo, spec, {}, {}).allowed, false);
});

test('spec guard covers repos with one plan per track', () => {
  const repo = mkRepo({ plan: false });
  fs.mkdirSync(path.join(repo, 'docs', 'plan', 'web'), { recursive: true });
  fs.writeFileSync(path.join(repo, 'docs', 'plan', 'web', 'plan_maestro.md'), '# plan\n');
  assert.equal(checkSpecWriteGuard(repo, 'docs/db/diseno_db.md', {}, {}).allowed, false);
});

test('spec guard ignores case where the file system does', { skip: process.platform === 'linux' }, () => {
  assert.equal(checkSpecWriteGuard(mkRepo(), 'DOCS/Architecture/ARCHITECTURE.md', {}, {}).allowed, false);
});

test('PreToolUse uses the checkout of the edited file, not the session one', () => {
  const main = mkRepo({ plan: false });
  const worktree = path.join(main, '.claude', 'worktrees', 'F01');
  fs.mkdirSync(path.join(worktree, 'docs', 'plan'), { recursive: true });
  fs.writeFileSync(path.join(worktree, '.git'), 'gitdir: x\n');
  fs.writeFileSync(path.join(worktree, 'docs', 'plan', 'plan_maestro.md'), '# plan\n');
  const output = runClaudeHook(
    'project-suite-pretool.js',
    { cwd: main, tool_input: { file_path: path.join(worktree, 'docs', 'architecture', 'architecture.md') } },
    { CLAUDE_PROJECT_DIR: main }
  );
  assert.equal(output.hookSpecificOutput.permissionDecision, 'deny');
});

test('a config.json saved with BOM keeps stopGate block, and warn reaches the user', () => {
  const repo = mkRepo();
  mkBoard(repo, 1);
  fs.mkdirSync(path.join(repo, '.project-suite'), { recursive: true });
  const write = (stopGate) => fs.writeFileSync(
    path.join(repo, '.project-suite', 'config.json'),
    '\uFEFF' + JSON.stringify({ pythonBin: process.execPath, hooks: { stopGate } })
  );
  write('block');
  assert.equal(runClaudeHook('project-suite-stop.js', { cwd: repo }).decision, 'block');
  write('warn');
  assert.match(runClaudeHook('project-suite-stop.js', { cwd: repo }).systemMessage, /tablero/);
});

test('a relative pythonBin in a worktree resolves to the main checkout', () => {
  const main = mkRepo();
  const worktree = path.join(main, '.claude', 'worktrees', 'x');
  fs.mkdirSync(worktree, { recursive: true });
  fs.writeFileSync(path.join(worktree, '.git'), `gitdir: ${path.join(main, '.git', 'worktrees', 'x')}\n`);
  fs.mkdirSync(path.join(main, '.venv'));
  fs.writeFileSync(path.join(main, '.venv', 'python'), '');
  assert.equal(resolvePythonBin({ pythonBin: '.venv/python' }, worktree), path.join(main, '.venv', 'python'));
  // A plain worktree has no .project-suite/: the main checkout's settings still apply.
  fs.mkdirSync(path.join(main, '.project-suite'), { recursive: true });
  fs.writeFileSync(path.join(main, '.project-suite', 'config.json'), '{"hooks":{"protectSpecs":false}}');
  assert.equal(require('../../hooks/project-suite-config').getToolsConfig(worktree).hooks.protectSpecs, false);
  assert.equal(resolvePythonBin({ pythonBin: '.venv/python' }, main), '.venv/python');
});

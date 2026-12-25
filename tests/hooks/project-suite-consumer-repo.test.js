// project-suite — hooks inside a consumer repo: no scripts/ of its own, worktrees,
// repo rules, pending items, and no noise about things this change did not touch.

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const { getToolsConfig, mainCheckout } = require('../../hooks/project-suite-config');
const {
  backupPlanFile,
  buildPromptGraphContext,
  evaluateStopGate,
  extractPromptIdentifiers,
  runPostEditLint,
} = require('../../hooks/project-suite-guardrails');
const { buildSessionText, buildSubagentText, pendingNote } = require('../../hooks/project-suite-runtime');

const HOOKS = path.join(__dirname, '..', '..', 'hooks');
const hasRuff = !spawnSync('ruff', ['--version']).error;

function write(root, relative, text) {
  const file = path.join(root, relative);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, text);
  return file;
}

function mkRepo(mode = 'estricto') {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'ps-consumer-'));
  fs.mkdirSync(path.join(repo, '.git'));
  if (mode) write(repo, '.project-suite/mode', mode);
  return repo;
}

function git(cwd, ...args) {
  const result = spawnSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@example.com', '-c', 'commit.gpgsign=false', ...args], { cwd, encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
}

function mkWorktree(main) {
  const wt = path.join(main, '.claude', 'worktrees', 'w1');
  write(wt, '.git', `gitdir: ${path.join(main, '.git', 'worktrees', 'w1')}\n`);
  return wt;
}

test('the reminder names only what the repo has', () => {
  const repo = mkRepo();
  const bare = buildSessionText(repo);
  assert.match(bare, /MODO ESTRICTO/);
  assert.match(bare, /no tiene plan ni tablero/);
  assert.doesNotMatch(bare, /architecture\.md|diseno_db\.md|--rutas/);

  write(repo, 'docs/task/tareas.md', '# t');
  write(repo, 'docs/architecture/architecture.md', '# a');
  const full = buildSessionText(repo);
  assert.match(full, /Tablero: `.*tablero\.py"?` \(--rutas/);
  assert.match(full, /Si tocas architecture\.md: auditar-coherencia/);
  assert.doesNotMatch(full, /diseno_db\.md/);
  const board = full.match(/Tablero: `\S+ "?([^"`]+)"?`/)[1];
  assert.ok(fs.existsSync(board), `${board} debe existir`);
});

test('every mode has an adapted text, and off says nothing', () => {
  for (const [mode, expected] of [['relajado', /MODO RELAJADO/], ['delegacion-total', /1 o 2 archivos[\s\S]*verificar-dod en verde/]]) {
    assert.match(buildSessionText(mkRepo(mode)), expected);
  }
  const off = mkRepo('off');
  write(off, '.project-suite/reglas.md', '- regla');
  assert.equal(buildSessionText(off), '');
  assert.equal(buildSubagentText(off), '');
});

test('a boardTool of the repo replaces tablero.py in the reminder', () => {
  const repo = mkRepo();
  write(repo, 'docs/task/tareas.md', '# t');
  write(repo, '.project-suite/config.json', JSON.stringify({ boardTool: '-m scripts.indice' }));
  const text = buildSessionText(repo);
  assert.match(text, /-m scripts\.indice`; al cerrar Sub fase regenera/);
  assert.doesNotMatch(text, /--rutas/);
});

test('rules reach the session and the subagents, also from a worktree', () => {
  const main = mkRepo();
  write(main, '.project-suite/reglas.md', '\uFEFF- nunca fusiones sin permiso\n');
  const wt = mkWorktree(main);
  assert.equal(mainCheckout(wt), main);
  assert.equal(mainCheckout(main), null);
  assert.match(buildSessionText(main), /nunca fusiones sin permiso/);
  assert.match(buildSessionText(wt), /nunca fusiones sin permiso/);

  write(wt, '.project-suite/mode', 'estricto');
  write(main, 'docs/task/tareas.md', '# t');
  assert.match(buildSessionText(wt), /están en el repo principal/);
  assert.doesNotMatch(buildSessionText(wt), /no tiene plan/);

  const run = (cwd) => spawnSync(process.execPath, [path.join(HOOKS, 'project-suite-subagent.js')], {
    input: JSON.stringify({ cwd }), encoding: 'utf8', env: { ...process.env, CLAUDE_PROJECT_DIR: '', PROJECT_SUITE_MODE: '' },
  });
  const output = JSON.parse(run(wt).stdout).hookSpecificOutput;
  assert.equal(output.hookEventName, 'SubagentStart');
  assert.match(output.additionalContext, /nunca fusiones sin permiso/);
  assert.doesNotMatch(output.additionalContext, /MODO ESTRICTO/);
  assert.match(output.additionalContext, /Comandos lentos/);
  assert.equal(run(mkRepo(null)).stdout, '');
});

test('long rules are cut with a notice', () => {
  const repo = mkRepo();
  write(repo, '.project-suite/reglas.md', 'x'.repeat(9000));
  const text = buildSubagentText(repo);
  assert.match(text, /Nunca `git config` en una worktree/);
  assert.ok(text.length < 5000);
  assert.match(text, /recortado/);
});

test('pending items: overdue first, done ones hidden, list capped', () => {
  const repo = mkRepo();
  assert.equal(pendingNote(repo), '');
  write(repo, '.project-suite/pendientes.md', [
    '# Pendientes', '- [ ] sin fecha', '- [ ] 2026-05-10 — hoy toca', '- [x] 2026-01-01 — hecho',
    '- [ ] 2026-05-01 — atrasado', '- [ ] 2026-06-01 — luego',
  ].join('\r\n'));
  assert.deepEqual(pendingNote(repo, new Date(2026, 4, 10, 23, 30)).split('\n').slice(1), [
    '- VENCIDO 2026-05-01: atrasado', '- VENCE HOY: hoy toca', '- 2026-06-01: luego', '- sin fecha',
  ]);
  write(repo, '.project-suite/pendientes.md', '- [ ] a\n'.repeat(12));
  assert.match(pendingNote(repo), /y 4 más/);
});

test('plan and board files are backed up before an edit; other files are not', () => {
  const repo = mkRepo();
  const plan = write(repo, 'docs/plan/plan_maestro.md', 'antes');
  const saved = backupPlanFile(repo, plan);
  assert.equal(fs.readFileSync(saved, 'utf8'), 'antes');
  assert.match(saved.replace(/\\/g, '/'), /respaldos\/docs__plan__plan_maestro\.md\/\d+\.bak$/);
  assert.equal(backupPlanFile(repo, plan), saved);
  assert.equal(backupPlanFile(repo, write(repo, 'src/a.md', 'x')), null);
  assert.equal(backupPlanFile(repo, path.join(os.tmpdir(), 'docs', 'plan', 'x.md')), null);
  assert.equal(backupPlanFile(mkRepo(null), plan), null);
});

test('lint ignores repos without project-suite and files outside the repo', () => {
  const never = () => { throw new Error('no debe correr nada'); };
  const config = { hooks: { postEditLint: true } };
  const plain = mkRepo(null);
  assert.deepEqual(runPostEditLint(plain, write(plain, 'a.py', 'import os\n'), config, never), { ok: true, skipped: true });
  const outside = write(mkRepo(null), 'b.py', 'import os\n');
  assert.deepEqual(runPostEditLint(mkRepo(), outside, config, never), { ok: true, skipped: true });
});

test('ruff reports only what the change adds over HEAD', { skip: !hasRuff && 'ruff no instalado' }, () => {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), 'ps-ruff-'));
  git(repo, 'init', '-q');
  write(repo, '.project-suite/mode', 'estricto');
  write(repo, 'ruff.toml', '[lint]\nselect = ["F"]\n');
  const file = write(repo, 'a.py', 'import os\n');
  git(repo, 'add', 'a.py');
  git(repo, 'commit', '-qm', 'base');

  const config = getToolsConfig(repo);
  assert.deepEqual(runPostEditLint(repo, write(repo, 'a.py', '\n\nimport os\nx = 1\n'), config), { ok: true });
  write(repo, 'a.py', 'import os\nimport sys\n');
  const result = runPostEditLint(repo, file, config);
  assert.equal(result.ok, false);
  assert.match(result.output, /a\.py:2 F401 .*sys/);
  assert.doesNotMatch(result.output, /`os`/);
  assert.equal(runPostEditLint(repo, write(repo, 'nuevo.py', 'import os\n'), config).ok, false);
});

test('the stop gate uses the plugin board when the repo has none', () => {
  const python = spawnSync('python', ['--version']).error ? 'python3' : 'python';
  const repo = mkRepo();
  const config = { pythonBin: python, boardTool: 'scripts/tablero.py', hooks: { stopGate: 'warn' } };
  assert.deepEqual(evaluateStopGate(repo, config), { action: 'allow' });
  write(repo, 'docs/task/tareas.md', '# hecho a mano\n');
  assert.deepEqual(evaluateStopGate(repo, config), { action: 'allow' }, 'sin marcadores no hay nada que reclamar');
  write(repo, 'docs/task/tareas.md', '<!-- indice-tareas:inicio -->\n<!-- indice-tareas:fin -->\n');
  write(repo, 'docs/task/fases/F01-a.md', '## [ ] Fase 1 — A\n\n- [ ] Tarea 1.1.1: x\n');
  assert.match(evaluateStopGate(repo, config).reason, /indice desactualizado/);
});

test('short names match exactly but never by prefix', () => {
  const repo = mkRepo();
  write(repo, '.project-suite/codegraph-prompt-index.json', JSON.stringify({
    version: 1,
    byName: { rutas: [['rutas', 'function', 'a.py', 1, 2]], usototal: [['usoTotal', 'function', 'b.py', 1, 0]] },
  }));
  const config = { hooks: { promptGraphContext: true, promptGraphContextTimeoutMs: 500 } };
  assert.match(buildPromptGraphContext(repo, 'revisa rutas()', config).context, /rutas \(function\)/);
  assert.equal(buildPromptGraphContext(repo, 'revisa uso()', config).context, '');
});

test('prose and messages from other sessions are not identifiers', () => {
  assert.deepEqual(extractPromptIdentifiers('listo (ver abajo), los archivo(s) y repo (el otro)'), []);
  assert.deepEqual(extractPromptIdentifiers('revisa calcula() y total(x)'), ['calcula', 'total']);
  assert.deepEqual(extractPromptIdentifiers('<cross-session-message from="x">mira getToolsConfig</cross-session-message>'), []);
  assert.deepEqual(extractPromptIdentifiers('hola <system-reminder>usa getToolsConfig</system-reminder> miFuncion'), ['miFuncion']);
});

test('a long pending item says where the rest is', () => {
  const repo = mkRepo();
  fs.writeFileSync(path.join(repo, '.project-suite', 'pendientes.md'), `# Pendientes\n\n- [ ] ${'x'.repeat(300)}\n`);
  assert.match(pendingNote(repo), /x{200}… \[sigue en pendientes\.md:3\]/);
});

test('a repo with only its own tablero.py is still told where the other scripts are', () => {
  const repo = mkRepo();
  fs.mkdirSync(path.join(repo, 'scripts'), { recursive: true });
  fs.writeFileSync(path.join(repo, 'scripts', 'tablero.py'), '');
  assert.match(buildSubagentText(repo), /python scripts\/X\.py/);
});

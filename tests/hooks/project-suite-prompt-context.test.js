// project-suite — tests for the opt-in UserPromptSubmit graph-context hook
// (hooks/project-suite-prompt-context.js + buildPromptGraphContext in guardrails).

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const { DEFAULT_TOOLS_CONFIG, getToolsConfig, getToolsConfigPath } = require('../../hooks/project-suite-config');
const { buildPromptGraphContext, extractPromptIdentifiers } = require('../../hooks/project-suite-guardrails');

const CLI = path.join(__dirname, '..', '..', 'hooks', 'project-suite-prompt-context.js');

function mkRepo({ db = false, config = null } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ps-prompt-ctx-'));
  fs.mkdirSync(path.join(dir, '.git'));
  fs.mkdirSync(path.join(dir, '.project-suite'), { recursive: true });
  if (db) fs.writeFileSync(path.join(dir, '.project-suite', 'codegraph.db'), '');
  if (config !== null) {
    fs.writeFileSync(getToolsConfigPath(dir), JSON.stringify(config));
  }
  return dir;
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

const ENABLED = { pythonBin: 'py-stub', hooks: { promptGraphContext: true } };

test('config: promptGraphContext defaults to false and only === true survives', () => {
  assert.equal(DEFAULT_TOOLS_CONFIG.hooks.promptGraphContext, false);
  const repo = mkRepo();
  assert.equal(getToolsConfig(repo).hooks.promptGraphContext, false);
  const write = (v) => fs.writeFileSync(getToolsConfigPath(repo), JSON.stringify({ hooks: { promptGraphContext: v } }));
  write(true);
  assert.equal(getToolsConfig(repo).hooks.promptGraphContext, true);
  write('yes');
  assert.equal(getToolsConfig(repo).hooks.promptGraphContext, false);
  write(1);
  assert.equal(getToolsConfig(repo).hooks.promptGraphContext, false);
});

test('Test 1: disabled/absent promptGraphContext -> skipped, spawns nothing', () => {
  const repo = mkRepo({ db: true });
  let called = false;
  const runner = () => { called = true; return { status: 0, stdout: '[]', stderr: '' }; };
  for (const cfg of [null, {}, { hooks: {} }, { hooks: { promptGraphContext: false } }]) {
    assert.deepEqual(
      buildPromptGraphContext(repo, 'revisa buildPromptGraphContext', cfg, runner),
      { ok: true, skipped: true, context: '' }
    );
  }
  assert.equal(called, false);
});

test('Test 2: enabled but no codegraph.db -> skipped, spawns nothing', () => {
  const repo = mkRepo({ db: false });
  let called = false;
  const runner = () => { called = true; return { status: 0, stdout: '[]', stderr: '' }; };
  assert.deepEqual(
    buildPromptGraphContext(repo, 'revisa buildPromptGraphContext', ENABLED, runner),
    { ok: true, skipped: true, context: '' }
  );
  assert.equal(called, false);
});

test('Test 3: enabled + db + runner -> block with <=5 symbols, archivo:linea, callers, <=1500 chars', () => {
  const repo = mkRepo({ db: true });
  const rows = [
    { name: 'buildPromptGraphContext', kind: 'function', file_path: 'hooks/project-suite-guardrails.js', line_start: 190, callers_count: 3 },
    { name: 'extractPromptIdentifiers', kind: 'function', file_path: 'hooks/project-suite-guardrails.js', line_start: 150, callers_count: 1 },
    { name: 'snake_case_tool', kind: 'variable', file_path: 'src/tool.py', line_start: 42, callers_count: 0 },
    { name: 'PascalCaseSymbol', kind: 'class', file_path: 'src/widget.ts', line_start: 7, callers_count: 9 },
    { name: 'extraSymbol', kind: 'function', file_path: 'src/extra.astro', line_start: 99, callers_count: 2 },
    { name: 'sixthShouldBeCut', kind: 'function', file_path: 'src/sixth.js', line_start: 1, callers_count: 5 },
  ];
  const calls = [];
  const runner = (bin, args, opts) => {
    calls.push([bin, args, opts]);
    return { status: 0, stdout: JSON.stringify(rows), stderr: '' };
  };
  const result = buildPromptGraphContext(
    repo,
    'revisa buildPromptGraphContext, snake_case_tool y PascalCaseSymbol en app.py',
    ENABLED,
    runner
  );
  assert.equal(result.ok, true);
  assert.equal(result.skipped, false);
  assert.match(result.context, /^\[project-suite-ctx\]/);
  assert.match(result.context, /- buildPromptGraphContext \(function\) @ hooks\/project-suite-guardrails\.js:190 — callers: 3/);
  assert.match(result.context, /hooks\/project-suite-guardrails\.js:150 — callers: 1/);
  assert.doesNotMatch(result.context, /sixthShouldBeCut/);
  assert.equal(result.context.split('\n').length, 6); // header + 5 symbols
  assert.ok(result.context.length <= 1500, `context ${result.context.length} > 1500`);

  assert.equal(calls.length, 1);
  const [bin, args, opts] = calls[0];
  assert.equal(bin, 'py-stub');
  assert.match(args[0].replace(/\\/g, '/'), /scripts\/code_graph\.py$/);
  assert.deepEqual(args.slice(1, 3), ['find', '--root']);
  assert.equal(args[3], repo);
  assert.equal(args[4], '--identifiers');
  const ids = args[5].split(',');
  assert.ok(ids.includes('buildPromptGraphContext'));
  assert.ok(ids.includes('snake_case_tool'));
  assert.ok(ids.includes('PascalCaseSymbol'));
  assert.ok(ids.includes('app.py'));
  assert.deepEqual(args.slice(6), ['--limit', '5', '--json']);
  assert.equal(opts.cwd, repo);
  assert.equal(opts.timeout, 280);
  assert.equal(opts.env.PYTHONUTF8, '1');

  // Strict cap: a pathological row must be truncated to <= 1500 chars.
  const longRunner = () => ({
    status: 0,
    stderr: '',
    stdout: JSON.stringify([0, 1, 2, 3, 4].map((i) => ({
      name: 'x'.repeat(400) + i, kind: 'function',
      file_path: 'src/' + 'y'.repeat(400) + '.py', line_start: 1, callers_count: 1,
    }))),
  });
  const capped = buildPromptGraphContext(repo, 'revisa buildPromptGraphContext', ENABLED, longRunner);
  assert.equal(capped.ok, true);
  assert.ok(capped.context.length <= 1500, `capped ${capped.context.length} > 1500`);
});

test('Test 4: runner error/timeout/invalid JSON -> stderr, context "", CLI exits 0', () => {
  const repo = mkRepo({ db: true });
  const failing = () => ({ status: 1, stdout: '', stderr: 'boom' });
  const [r1, e1] = captureStderr(() => buildPromptGraphContext(repo, 'revisa buildPromptGraphContext', ENABLED, failing));
  assert.deepEqual(r1, { ok: false, skipped: false, context: '' });
  assert.match(e1, /buildPromptGraphContext fallo/);
  assert.match(e1, /boom/);

  const throwing = () => { throw new Error('spawn exploded'); };
  const [r2, e2] = captureStderr(() => buildPromptGraphContext(repo, 'revisa buildPromptGraphContext', ENABLED, throwing));
  assert.deepEqual(r2, { ok: false, skipped: false, context: '' });
  assert.match(e2, /spawn exploded/);

  const timedOut = () => ({ error: Object.assign(new Error('ETIMEDOUT'), { code: 'ETIMEDOUT' }), status: null, stdout: '', stderr: '' });
  const [r3, e3] = captureStderr(() => buildPromptGraphContext(repo, 'revisa buildPromptGraphContext', ENABLED, timedOut));
  assert.deepEqual(r3, { ok: false, skipped: false, context: '' });
  assert.match(e3, /ETIMEDOUT/);

  const badJson = () => ({ status: 0, stdout: 'not-json', stderr: '' });
  const [r4, e4] = captureStderr(() => buildPromptGraphContext(repo, 'revisa buildPromptGraphContext', ENABLED, badJson));
  assert.deepEqual(r4, { ok: false, skipped: false, context: '' });
  assert.match(e4, /JSON invalido/);

  // CLI integration: pythonBin=node makes the .py script fail deterministically;
  // the hook must still exit 0 and never block the user's prompt.
  const cliRepo = mkRepo({
    db: true,
    config: { pythonBin: process.execPath, hooks: { promptGraphContext: true } },
  });
  const cli = spawnSync(process.execPath, [CLI], {
    input: JSON.stringify({ prompt: 'revisa buildPromptGraphContext por favor' }),
    encoding: 'utf8',
    cwd: cliRepo,
    env: { ...process.env, CLAUDE_PROJECT_DIR: cliRepo },
  });
  assert.equal(cli.status, 0, `CLI debe salir 0, salio ${cli.status}: ${cli.stderr}`);
  assert.equal(cli.stdout, '');
});

test('Test 5: extractPromptIdentifiers -> camelCase, snake_case, PascalCase, filenames; filters stopwords', () => {
  const ids = extractPromptIdentifiers(
    'el la cuando para the and this buildPromptGraphContext snake_case_tool PascalCaseSymbol app.py revisa project-suite-guardrails.js buildPromptGraphContext'
  );
  assert.ok(ids.includes('buildPromptGraphContext'));
  assert.ok(ids.includes('snake_case_tool'));
  assert.ok(ids.includes('PascalCaseSymbol'));
  assert.ok(ids.includes('app.py'));
  assert.ok(ids.includes('project-suite-guardrails.js'));
  for (const stop of ['cuando', 'para', 'the', 'and', 'this', 'revisa']) {
    assert.ok(!ids.includes(stop), `${stop} es stopword y no debe extraerse`);
  }
  // unique + cap of 12
  assert.equal(new Set(ids).size, ids.length);
  assert.ok(ids.length <= 12);
  assert.deepEqual(extractPromptIdentifiers(''), []);
  assert.deepEqual(extractPromptIdentifiers(null), []);
  assert.deepEqual(extractPromptIdentifiers('hola mundo feliz'), []);
});

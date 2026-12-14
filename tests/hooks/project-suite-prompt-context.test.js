// project-suite — tests for the opt-in UserPromptSubmit graph-context hook
// (hooks/project-suite-prompt-context.js + buildPromptGraphContext in guardrails).
// The hook reads .project-suite/codegraph-prompt-index.json directly from Node
// (no Python): { version: 1, byName: { "<lower>": [[name, kind, file_path, line_start, callers_count], ...] } }

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const { DEFAULT_TOOLS_CONFIG, getToolsConfig, getToolsConfigPath } = require('../../hooks/project-suite-config');
const {
  buildPromptGraphContext,
  extractPromptIdentifiers,
  resolvePythonBin,
  runPostEditGraphSync,
} = require('../../hooks/project-suite-guardrails');

const CLI = path.join(__dirname, '..', '..', 'hooks', 'project-suite-prompt-context.js');
const CACHE_NAME = 'codegraph-prompt-index.json';

function mkRepo({ cache = undefined, config = null } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ps-prompt-ctx-'));
  fs.mkdirSync(path.join(dir, '.git'));
  fs.mkdirSync(path.join(dir, '.project-suite'), { recursive: true });
  if (cache !== undefined) {
    const raw = typeof cache === 'string' ? cache : JSON.stringify({ version: 1, byName: cache });
    fs.writeFileSync(path.join(dir, '.project-suite', CACHE_NAME), raw);
  }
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

function runCli(repo, promptText) {
  return spawnSync(process.execPath, [CLI], {
    input: JSON.stringify({ prompt: promptText }),
    encoding: 'utf8',
    cwd: repo,
    env: { ...process.env, CLAUDE_PROJECT_DIR: repo },
  });
}

const ENABLED = { hooks: { promptGraphContext: true, promptGraphContextTimeoutMs: 500 } };

const SAMPLE_BY_NAME = {
  buildpromptgraphcontext: [['buildPromptGraphContext', 'function', 'hooks/project-suite-guardrails.js', 190, 3]],
  extractpromptidentifiers: [['extractPromptIdentifiers', 'function', 'hooks/project-suite-guardrails.js', 150, 1]],
  snake_case_tool: [['snake_case_tool', 'variable', 'src/tool.py', 42, 0]],
  pascalcasesymbol: [['PascalCaseSymbol', 'class', 'src/widget.ts', 7, 9]],
};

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

test('config: promptGraphContextTimeoutMs defaults to 500, valid range 50..10000 integer', () => {
  assert.equal(DEFAULT_TOOLS_CONFIG.hooks.promptGraphContextTimeoutMs, 500);
  const repo = mkRepo();
  assert.equal(getToolsConfig(repo).hooks.promptGraphContextTimeoutMs, 500);
  const write = (v) => fs.writeFileSync(
    getToolsConfigPath(repo),
    JSON.stringify({ hooks: { promptGraphContext: true, promptGraphContextTimeoutMs: v } })
  );
  write(250);
  assert.equal(getToolsConfig(repo).hooks.promptGraphContextTimeoutMs, 250);
  write(50);
  assert.equal(getToolsConfig(repo).hooks.promptGraphContextTimeoutMs, 50);
  write(10000);
  assert.equal(getToolsConfig(repo).hooks.promptGraphContextTimeoutMs, 10000);
  for (const bad of [49, 10001, 0, -10, 250.5, '500', null, true]) {
    write(bad);
    assert.equal(getToolsConfig(repo).hooks.promptGraphContextTimeoutMs, 500, `valor ${bad} debe caer a 500`);
  }
  // absent -> default
  fs.writeFileSync(getToolsConfigPath(repo), JSON.stringify({ hooks: { promptGraphContext: true } }));
  assert.equal(getToolsConfig(repo).hooks.promptGraphContextTimeoutMs, 500);
});

test('resolvePythonBin: config wins, then PROJECT_SUITE_PYTHON, then python', () => {
  const saved = process.env.PROJECT_SUITE_PYTHON;
  delete process.env.PROJECT_SUITE_PYTHON;
  try {
    assert.equal(resolvePythonBin({ pythonBin: 'py-stub' }), 'py-stub');
    assert.equal(resolvePythonBin({}), 'python');
    assert.equal(resolvePythonBin(null), 'python');
    process.env.PROJECT_SUITE_PYTHON = 'env-py';
    assert.equal(resolvePythonBin({}), 'env-py');
    assert.equal(resolvePythonBin({ pythonBin: 'py-stub' }), 'py-stub');
    assert.equal(resolvePythonBin(null), 'env-py');
  } finally {
    if (saved === undefined) delete process.env.PROJECT_SUITE_PYTHON;
    else process.env.PROJECT_SUITE_PYTHON = saved;
  }
});

test('runPostEditGraphSync uses resolvePythonBin (env fallback when config has no pythonBin)', () => {
  const repo = mkRepo({ cache: {} });
  fs.writeFileSync(path.join(repo, '.project-suite', 'codegraph.db'), '');
  const file = path.join(repo, 'app.py');
  fs.writeFileSync(file, 'print(1)\n');
  const saved = process.env.PROJECT_SUITE_PYTHON;
  process.env.PROJECT_SUITE_PYTHON = 'env-py';
  try {
    const calls = [];
    const runner = (bin, args, opts) => { calls.push([bin, args, opts]); return { status: 0, stdout: '', stderr: '' }; };
    const result = runPostEditGraphSync(repo, file, {}, runner);
    assert.deepEqual(result, { ok: true, skipped: false });
    assert.equal(calls[0][0], 'env-py');
  } finally {
    if (saved === undefined) delete process.env.PROJECT_SUITE_PYTHON;
    else process.env.PROJECT_SUITE_PYTHON = saved;
  }
});

test('AC2: disabled key -> skipped without reading cache; no identifiers -> skipped before disk', () => {
  // Corrupt cache proves the fast-path never touches disk on these returns:
  // reading it would yield ok:false instead of skipped.
  const repo = mkRepo({ cache: '{corrupt json' });
  for (const cfg of [null, undefined, {}, { hooks: {} }, { hooks: { promptGraphContext: false } }, { hooks: { promptGraphContext: 'yes' } }]) {
    assert.deepEqual(
      buildPromptGraphContext(repo, 'revisa buildPromptGraphContext', cfg),
      { ok: true, skipped: true, context: '' }
    );
  }
  // Enabled but prompt has no extractable identifiers.
  assert.deepEqual(extractPromptIdentifiers('hola mundo feliz'), []);
  assert.deepEqual(
    buildPromptGraphContext(repo, 'hola mundo feliz', ENABLED),
    { ok: true, skipped: true, context: '' }
  );
  assert.deepEqual(
    buildPromptGraphContext(repo, '', ENABLED),
    { ok: true, skipped: true, context: '' }
  );
});

test('AC3: missing cache -> skipped/context ""; corrupt JSON -> ok:false, 1 stderr line, CLI exits 0', () => {
  const noCache = mkRepo();
  assert.deepEqual(
    buildPromptGraphContext(noCache, 'revisa buildPromptGraphContext', ENABLED),
    { ok: true, skipped: true, context: '' }
  );
  const cliMissing = runCli(noCache, 'revisa buildPromptGraphContext por favor');
  assert.equal(cliMissing.status, 0, `CLI debe salir 0: ${cliMissing.stderr}`);
  assert.equal(cliMissing.stdout, '');

  const corrupt = mkRepo({ cache: '{not json' });
  const [result, errText] = captureStderr(() => buildPromptGraphContext(corrupt, 'revisa buildPromptGraphContext', ENABLED));
  assert.deepEqual(result, { ok: false, skipped: false, context: '' });
  assert.ok(errText.trim().length > 0);
  assert.equal(errText.trim().split('\n').length, 1, `stderr debe ser 1 sola linea: ${JSON.stringify(errText)}`);

  const cliCorruptRepo = mkRepo({
    cache: '{not json',
    config: { hooks: { promptGraphContext: true } },
  });
  const cli = runCli(cliCorruptRepo, 'revisa buildPromptGraphContext por favor');
  assert.equal(cli.status, 0, `CLI debe salir 0, salio ${cli.status}: ${cli.stderr}`);
  assert.equal(cli.stdout, '');
  const stderrLines = cli.stderr.trim() === '' ? 0 : cli.stderr.trim().split('\n').length;
  assert.ok(stderrLines <= 1, `CLI stderr debe tener maximo 1 linea, tuvo ${stderrLines}: ${JSON.stringify(cli.stderr)}`);
});

test('AC4: <=5 symbols, archivo:linea, callers y <=1500 chars (incl. truncado limpio)', () => {
  const byName = {
    buildpromptgraphcontext: [
      ['buildPromptGraphContext', 'function', 'hooks/project-suite-guardrails.js', 190, 3],
      ['extractPromptIdentifiers', 'function', 'hooks/project-suite-guardrails.js', 150, 1],
      ['snake_case_tool', 'variable', 'src/tool.py', 42, 0],
      ['PascalCaseSymbol', 'class', 'src/widget.ts', 7, 9],
      ['extraSymbol', 'function', 'src/extra.astro', 99, 2],
      ['sixthShouldBeCut', 'function', 'src/sixth.js', 1, 5],
    ],
  };
  const repo = mkRepo({ cache: byName });
  const result = buildPromptGraphContext(
    repo,
    'revisa buildPromptGraphContext, snake_case_tool y PascalCaseSymbol en app.py',
    ENABLED
  );
  assert.equal(result.ok, true);
  assert.equal(result.skipped, false);
  assert.match(result.context, /^\[project-suite-ctx\]/);
  assert.match(result.context, /- buildPromptGraphContext \(function\) @ hooks\/project-suite-guardrails\.js:190 — callers: 3/);
  assert.match(result.context, /hooks\/project-suite-guardrails\.js:150 — callers: 1/);
  assert.doesNotMatch(result.context, /sixthShouldBeCut/);
  assert.equal(result.context.split('\n').length, 6); // header + 5 symbols
  assert.ok(result.context.length <= 1500, `context ${result.context.length} > 1500`);

  // Prefix fallback fills the budget when exact ids are absent.
  const prefixRepo = mkRepo({ cache: SAMPLE_BY_NAME });
  const prefixed = buildPromptGraphContext(prefixRepo, 'revisa buildPromptGraph por favor', ENABLED);
  assert.equal(prefixed.ok, true);
  assert.match(prefixed.context, /buildPromptGraphContext/);

  // Strict cap: pathological rows must be truncated to <= 1500 chars.
  const longByName = {
    buildpromptgraphcontext: [0, 1, 2, 3, 4].map((i) => [
      'x'.repeat(400) + i, 'function', 'src/' + 'y'.repeat(400) + '.py', 1, 1,
    ]),
  };
  const longRepo = mkRepo({ cache: longByName });
  const capped = buildPromptGraphContext(longRepo, 'revisa buildPromptGraphContext', ENABLED);
  assert.equal(capped.ok, true);
  assert.ok(capped.context.length <= 1500, `capped ${capped.context.length} > 1500`);
});

test('timeout configurable: si se excede no inyecta nada y escribe 1 sola linea a stderr', () => {
  const byName = {};
  for (let i = 0; i < 30000; i++) {
    byName[`filler${i}`] = [[`filler${i}`, 'function', `src/f${i}.py`, i, 0]];
  }
  byName.targetonefunc = [['targetOneFunc', 'function', 'src/target.py', 1, 2]];
  const repo = mkRepo({ cache: byName });
  // 1 ms is below the config.json floor (50) on purpose: buildPromptGraphContext
  // receives the already-resolved config object, and 1 ms forces expiry while
  // reading/parsing/scanning the 30k-entry cache.
  const cfg = { hooks: { promptGraphContext: true, promptGraphContextTimeoutMs: 1 } };
  const [result, errText] = captureStderr(
    () => buildPromptGraphContext(repo, 'revisa zzzNopeIdent por favor', cfg)
  );
  assert.deepEqual(result, { ok: false, skipped: false, context: '' });
  assert.match(errText, /timeout/i);
  assert.equal(errText.trim().split('\n').length, 1, `stderr debe ser 1 sola linea: ${JSON.stringify(errText)}`);
});

test('escala: 30.000 simbolos, 10/10 corridas inyectando 2 simbolos nombrados en <500 ms', () => {
  const byName = {};
  for (let i = 0; i < 29998; i++) {
    byName[`filler${i}`] = [[`filler${i}`, 'function', `src/f${i}.py`, i, 0]];
  }
  byName.targetonefunc = [['targetOneFunc', 'function', 'src/target.py', 11, 4]];
  byName.targettwofunc = [['targetTwoFunc', 'function', 'src/target.py', 22, 7]];
  const repo = mkRepo({ cache: byName });
  for (let run = 0; run < 10; run++) {
    const t0 = Date.now();
    const result = buildPromptGraphContext(repo, 'revisa targetOneFunc y targetTwoFunc por favor', ENABLED);
    const elapsed = Date.now() - t0;
    assert.equal(result.ok, true, `corrida ${run}: ${JSON.stringify(result)}`);
    assert.match(result.context, /targetOneFunc \(function\) @ src\/target\.py:11 — callers: 4/);
    assert.match(result.context, /targetTwoFunc \(function\) @ src\/target\.py:22 — callers: 7/);
    assert.ok(elapsed < 500, `corrida ${run} tardo ${elapsed} ms (>= 500)`);
  }
});

test('CLI: con cache valido inyecta contexto en stdout y sale 0', () => {
  const repo = mkRepo({
    cache: SAMPLE_BY_NAME,
    config: { hooks: { promptGraphContext: true } },
  });
  const cli = runCli(repo, 'revisa buildPromptGraphContext por favor');
  assert.equal(cli.status, 0, `CLI debe salir 0, salio ${cli.status}: ${cli.stderr}`);
  assert.match(cli.stdout, /^\[project-suite-ctx\]/);
  assert.match(cli.stdout, /buildPromptGraphContext/);
});

test('extractPromptIdentifiers -> camelCase, snake_case, PascalCase, filenames; filters stopwords', () => {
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

// project-suite — tests for hooks/project-suite-agy-hook.js
//
// The Antigravity hook is a process contract: JSON on stdin, one JSON object
// on stdout. These tests run the real script in a temp repo.

const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const HOOK = path.resolve(__dirname, '..', '..', 'hooks', 'project-suite-agy-hook.js');

function mkRepo({ plan = true } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ps-agy-'));
  fs.mkdirSync(path.join(dir, '.git'));
  if (plan) {
    fs.mkdirSync(path.join(dir, 'docs', 'plan'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'docs', 'plan', 'plan_maestro.md'), '# plan\n');
  }
  return dir;
}

function runHook(payload, repo) {
  const env = { ...process.env };
  delete env.CLAUDE_PROJECT_DIR;
  delete env.PROJECT_SUITE_MODE;
  delete env.PROJECT_SUITE_ALLOW_SPEC_EDIT;

  const result = spawnSync(process.execPath, [HOOK], {
    cwd: repo,
    input: JSON.stringify({ cwd: repo, ...payload }),
    encoding: 'utf8',
    env,
  });
  assert.equal(result.status, 0, `hook fallo: ${result.stderr}`);
  return JSON.parse(result.stdout || '{}');
}

test('SessionStart injects the mode ruleset and heals the mode file', () => {
  const repo = mkRepo();
  const output = runHook({ hookEventName: 'SessionStart' }, repo);

  assert.ok(Array.isArray(output.injectSteps));
  assert.match(output.injectSteps[0].systemMessage.systemMessage, /MODO ESTRICTO/);
  assert.equal(fs.readFileSync(path.join(repo, '.project-suite', 'mode'), 'utf8'), 'estricto');
});

test('SessionStart is silent outside a project-suite repo', () => {
  const repo = mkRepo({ plan: false });
  assert.deepEqual(runHook({ hookEventName: 'SessionStart' }, repo), {});
  assert.equal(fs.existsSync(path.join(repo, '.project-suite', 'mode')), false);
});

test('PreToolUse denies a protected spec and allows other files', () => {
  const repo = mkRepo();
  const denied = runHook(
    {
      hookEventName: 'PreToolUse',
      toolCall: { name: 'write_file', args: { Path: path.join(repo, 'docs', 'architecture', 'architecture.md') } },
    },
    repo
  );
  assert.equal(denied.decision, 'deny');
  assert.match(denied.reason, /Spec protegida/);

  const allowed = runHook(
    {
      hookEventName: 'PreToolUse',
      toolCall: { name: 'write_file', args: { TargetFile: path.join(repo, 'src', 'app.py') } },
    },
    repo
  );
  assert.deepEqual(allowed, { decision: 'allow' });
});

test('PostToolUse is silent when there is nothing to lint', () => {
  const repo = mkRepo();
  const output = runHook(
    {
      hookEventName: 'PostToolUse',
      toolCall: { name: 'write_file', args: { Path: path.join(repo, 'missing.py') } },
    },
    repo
  );
  assert.deepEqual(output, {});
});

test('Stop does nothing when the turn is already a continuation', () => {
  const repo = mkRepo();
  const output = runHook(
    { hookEventName: 'Stop', continuationActive: true, fullyIdle: true },
    repo
  );
  assert.deepEqual(output, {});
});

test('Stop continues the turn when the board is stale and stopGate is block', () => {
  const repo = mkRepo();
  fs.mkdirSync(path.join(repo, 'scripts'), { recursive: true });
  // The gate runs `<pythonBin> scripts/tablero.py --verificar`; node as the
  // "python" makes the exit code deterministic.
  fs.writeFileSync(path.join(repo, 'scripts', 'tablero.py'), 'process.exit(1);\n');
  fs.mkdirSync(path.join(repo, '.project-suite'), { recursive: true });
  fs.writeFileSync(
    path.join(repo, '.project-suite', 'config.json'),
    JSON.stringify({ pythonBin: process.execPath, hooks: { stopGate: 'block' } })
  );

  const output = runHook(
    { hookEventName: 'Stop', continuationActive: false, fullyIdle: true },
    repo
  );
  assert.equal(output.decision, 'continue');
  assert.match(output.reason, /tablero\.py --verificar/);
});

test('Stop allows the turn when stopGate is warn', () => {
  const repo = mkRepo();
  fs.mkdirSync(path.join(repo, 'scripts'), { recursive: true });
  fs.writeFileSync(path.join(repo, 'scripts', 'tablero.py'), 'process.exit(1);\n');
  fs.mkdirSync(path.join(repo, '.project-suite'), { recursive: true });
  fs.writeFileSync(
    path.join(repo, '.project-suite', 'config.json'),
    JSON.stringify({ pythonBin: process.execPath, hooks: { stopGate: 'warn' } })
  );

  assert.deepEqual(runHook({ hookEventName: 'Stop', continuationActive: false }, repo), {});
});

function setupGraphContext(repo, { enabled }) {
  fs.mkdirSync(path.join(repo, '.project-suite'), { recursive: true });
  fs.writeFileSync(
    path.join(repo, '.project-suite', 'config.json'),
    JSON.stringify({ hooks: { promptGraphContext: enabled } })
  );
  fs.writeFileSync(
    path.join(repo, '.project-suite', 'codegraph-prompt-index.json'),
    JSON.stringify({
      version: 1,
      byName: {
        buildpromptgraphcontext: [['buildPromptGraphContext', 'function', 'hooks/project-suite-guardrails.js', 190, 3]],
      },
    })
  );
}

test('PreInvocation injects graph context at invocationNum 0 when promptGraphContext is on', () => {
  const repo = mkRepo();
  setupGraphContext(repo, { enabled: true });
  const output = runHook(
    { hookEventName: 'PreInvocation', invocationNum: 0, lastUserInput: 'revisa buildPromptGraphContext por favor' },
    repo
  );
  assert.ok(Array.isArray(output.injectSteps));
  assert.match(output.injectSteps[0].systemMessage.systemMessage, /buildPromptGraphContext/);
  assert.match(output.injectSteps[0].systemMessage.systemMessage, /hooks\/project-suite-guardrails\.js:190/);
});

test('PreInvocation does not re-inject after intermediate tool calls (invocationNum > 0)', () => {
  const repo = mkRepo();
  setupGraphContext(repo, { enabled: true });
  const output = runHook(
    { hookEventName: 'PreInvocation', invocationNum: 1, lastUserInput: 'revisa buildPromptGraphContext por favor' },
    repo
  );
  assert.deepEqual(output, {});
});

test('PreInvocation is silent when promptGraphContext is off', () => {
  const repo = mkRepo();
  setupGraphContext(repo, { enabled: false });
  const output = runHook(
    { hookEventName: 'PreInvocation', invocationNum: 0, lastUserInput: 'revisa buildPromptGraphContext por favor' },
    repo
  );
  assert.deepEqual(output, {});
});

test('PreInvocation persists /modo switch inside a project-suite repo', () => {
  const repo = mkRepo();
  const output = runHook(
    { hookEventName: 'PreInvocation', invocationNum: 0, lastUserInput: '/modo relajado' },
    repo
  );
  assert.deepEqual(output, {});
  assert.equal(fs.readFileSync(path.join(repo, '.project-suite', 'mode'), 'utf8'), 'relajado');
});

function setupReglas(repo) {
  fs.mkdirSync(path.join(repo, '.project-suite'), { recursive: true });
  fs.writeFileSync(path.join(repo, '.project-suite', 'reglas.md'), 'Regla de prueba del repo.');
}

test('PreToolUse invoke_subagent overwrites Prompt with the subagent rules', () => {
  const repo = mkRepo();
  setupReglas(repo);
  const output = runHook(
    {
      hookEventName: 'PreToolUse',
      toolCall: { name: 'invoke_subagent', args: { Prompt: 'Haz X' } },
    },
    repo
  );
  assert.equal(output.decision, 'allow');
  assert.ok(output.overwrite && typeof output.overwrite.Prompt === 'string');
  assert.match(output.overwrite.Prompt, /^Haz X\n\n---\n/);
  assert.match(output.overwrite.Prompt, /\.project-suite\/reglas\.md/);

  // Idempotent: a Prompt that already carries the rules is not duplicated.
  const again = runHook(
    {
      hookEventName: 'PreToolUse',
      toolCall: { name: 'invoke_subagent', args: { Prompt: output.overwrite.Prompt } },
    },
    repo
  );
  assert.deepEqual(again, { decision: 'allow' });
});

test('PreToolUse invoke_subagent outside a project-suite repo allows without overwrite', () => {
  const repo = mkRepo({ plan: false });
  const output = runHook(
    {
      hookEventName: 'PreToolUse',
      toolCall: { name: 'invoke_subagent', args: { Prompt: 'Haz X' } },
    },
    repo
  );
  assert.deepEqual(output, { decision: 'allow' });
});

test('PreToolUse finds the repo root when agy works in a subfolder', () => {
  const repo = mkRepo();
  const output = runHook({
    hookEventName: 'PreToolUse',
    cwd: path.join(repo, 'docs'),
    toolCall: { name: 'write_to_file', args: { TargetFile: path.join(repo, 'docs', 'architecture', 'architecture.md') } },
  }, repo);
  assert.equal(output.decision, 'deny');
});

test('a Stop warning reaches the next turn once', () => {
  const repo = mkRepo();
  fs.mkdirSync(path.join(repo, 'scripts'), { recursive: true });
  fs.writeFileSync(path.join(repo, 'scripts', 'tablero.py'), 'process.exit(1);\n');
  fs.mkdirSync(path.join(repo, '.project-suite'), { recursive: true });
  const config = path.join(repo, '.project-suite', 'config.json');
  fs.writeFileSync(config, JSON.stringify({ pythonBin: process.execPath, hooks: { stopGate: 'warn' } }));
  const next = { hookEventName: 'PreInvocation', invocationNum: 0, lastUserInput: 'hola' };

  runHook({ hookEventName: 'Stop' }, repo);
  assert.match(runHook(next, repo).injectSteps[0].systemMessage.systemMessage, /tablero/);
  assert.deepEqual(runHook(next, repo), {});
});

test('PostToolUse reports lint as a string that keeps saying the file was saved', () => {
  const repo = mkRepo();
  const file = path.join(repo, 'a.py');
  fs.writeFileSync(file, 'import os\n');
  if (spawnSync('ruff', ['--version']).error) return; // ruff is optional
  const output = runHook(
    { hookEventName: 'PostToolUse', toolCall: { name: 'write_to_file', args: { TargetFile: file } } }, repo);
  assert.equal(typeof output.overwriteResult, 'string');
  assert.match(output.overwriteResult, /se guardo[\s\S]*F401/);
});

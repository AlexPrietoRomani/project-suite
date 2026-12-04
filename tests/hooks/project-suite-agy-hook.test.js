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

#!/usr/bin/env node
// project-suite — shared guardrails for every harness (Node stdlib only).
//
// Three checks, one implementation each, reused by the Claude Code hooks,
// the Antigravity hook and the OpenCode plugin:
//   - checkSpecWriteGuard: block edits to the specs after planning.
//   - runPostEditLint: fast lint of the file just written.
//   - evaluateStopGate: warn/block when the board or architecture drifted.

const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');
const { isProjectSuiteRepo } = require('./project-suite-config');

const PROTECTED_SPECS = [
  'docs/description_proyecto.md',
  'docs/architecture/architecture.md',
  'docs/db/diseno_db.md',
];

const SPEC_GUARD_REASON =
  'Spec protegida tras planificacion (usa /nueva-fase, auditar-coherencia o PROJECT_SUITE_ALLOW_SPEC_EDIT=1).';

function toRelativePosix(repoRoot, filePath) {
  const absolute = path.isAbsolute(filePath)
    ? filePath
    : path.resolve(repoRoot, filePath);
  return path.relative(repoRoot, absolute).split(path.sep).join('/');
}

function readStdinJson() {
  try {
    const raw = fs.readFileSync(0, 'utf8');
    return raw.trim() ? JSON.parse(raw) : {};
  } catch (e) {
    return {};
  }
}

function checkSpecWriteGuard(repoRoot, filePath, config, env = process.env) {
  if (!filePath) return { allowed: true };
  if (!isProjectSuiteRepo(repoRoot)) return { allowed: true };
  if (!fs.existsSync(path.join(repoRoot, 'docs', 'plan', 'plan_maestro.md'))) {
    return { allowed: true };
  }
  if (config && config.hooks && config.hooks.protectSpecs === false) return { allowed: true };
  if (env && env.PROJECT_SUITE_ALLOW_SPEC_EDIT === '1') return { allowed: true };

  const relative = toRelativePosix(repoRoot, filePath);
  if (PROTECTED_SPECS.includes(relative)) {
    return { allowed: false, reason: SPEC_GUARD_REASON };
  }
  return { allowed: true };
}

function runLinter(command, args, cwd, timeout) {
  const result = spawnSync(command, args, { cwd, timeout, encoding: 'utf8' });
  if (result.error && result.error.code === 'ENOENT') return { ok: true, skipped: true };
  if (result.error) {
    return { ok: false, tool: command, output: String(result.error.message || result.error).slice(0, 1500) };
  }
  if (result.status !== 0) {
    const output = `${result.stdout || ''}${result.stderr || ''}`.trim().slice(0, 1500);
    return { ok: false, tool: command, output };
  }
  return { ok: true };
}

const GRAPH_SYNC_EXTS = new Set([
  '.py', '.js', '.mjs', '.ts', '.tsx', '.rs', '.r', '.sql', '.astro',
]);

function runPostEditGraphSync(repoRoot, filePath, config, runner) {
  const skipped = { ok: true, skipped: true };
  if (!repoRoot || !filePath) return skipped;

  const absolute = path.isAbsolute(filePath) ? filePath : path.resolve(repoRoot, filePath);
  if (!fs.existsSync(absolute)) return skipped;
  if (!GRAPH_SYNC_EXTS.has(path.extname(absolute).toLowerCase())) return skipped;
  // Opt-in estricto: sin db de grafo en el repo objetivo no se spawnea nada.
  if (!fs.existsSync(path.join(repoRoot, '.project-suite', 'codegraph.db'))) return skipped;

  const run = runner || (config && config.graphSyncRunner) || spawnSync;
  const pluginScript = path.join(__dirname, '..', 'scripts', 'code_graph.py');
  const repoScript = path.join(repoRoot, 'scripts', 'code_graph.py');
  const script = fs.existsSync(pluginScript) ? pluginScript : repoScript;
  if (!runner && !(config && config.graphSyncRunner) && !fs.existsSync(script)) {
    const error = `code_graph.py no encontrado (ni en el plugin ni en ${repoRoot})`;
    process.stderr.write(`project-suite: runPostEditGraphSync fallo: ${error}\n`);
    return { ok: false, skipped: false, error };
  }

  const pythonBin = (config && config.pythonBin) || process.env.PROJECT_SUITE_PYTHON || 'python';
  let result;
  try {
    result = run(pythonBin, [script, 'index', '--root', repoRoot, '--file', absolute], {
      cwd: repoRoot,
      timeout: 5000,
      encoding: 'utf8',
      env: { ...process.env, PYTHONUTF8: '1' },
    });
  } catch (e) {
    const error = String((e && e.message) || e).slice(0, 1500);
    process.stderr.write(`project-suite: runPostEditGraphSync fallo: ${error}\n`);
    return { ok: false, skipped: false, error };
  }
  if (!result || result.error || result.status !== 0) {
    const detail = result && result.error
      ? String(result.error.message || result.error)
      : `exit ${result ? result.status : '?'}`;
    const output = `${(result && result.stdout) || ''}${(result && result.stderr) || ''}`.trim();
    const error = output ? `${detail}: ${output}`.slice(0, 1500) : detail.slice(0, 1500);
    process.stderr.write(`project-suite: runPostEditGraphSync fallo: ${error}\n`);
    return { ok: false, skipped: false, error };
  }
  return { ok: true, skipped: false };
}

function runPostEditLint(repoRoot, filePath, config, runner) {
  // Grafo vivo: independiente del lint (su opt-in es la db); nunca rompe el hook.
  try {
    runPostEditGraphSync(repoRoot, filePath, config, runner);
  } catch (e) {
    process.stderr.write(`project-suite: runPostEditGraphSync fallo: ${String((e && e.message) || e)}\n`);
  }
  if (!config || !config.hooks || config.hooks.postEditLint === false) {
    return { ok: true, skipped: true };
  }
  if (!filePath) return { ok: true, skipped: true };

  const absolute = path.isAbsolute(filePath) ? filePath : path.resolve(repoRoot, filePath);
  if (!fs.existsSync(absolute)) return { ok: true, skipped: true };

  const ext = path.extname(absolute).toLowerCase();
  if (ext === '.py') {
    return runLinter('ruff', ['check', '--no-fix', absolute], repoRoot, 5000);
  }
  if (ext === '.rs' && fs.existsSync(path.join(repoRoot, 'Cargo.toml'))) {
    return runLinter('cargo', ['clippy', '--message-format=short', '--quiet'], repoRoot, 8000);
  }
  return { ok: true, skipped: true };
}

function runPython(repoRoot, config, script, args, timeout) {
  const pythonBin = (config && config.pythonBin) || 'python';
  return spawnSync(pythonBin, [script, ...args], {
    cwd: repoRoot,
    timeout,
    encoding: 'utf8',
  });
}

function evaluateStopGate(repoRoot, config, alreadyContinued = false) {
  if (alreadyContinued === true) return { action: 'allow' };
  if (config && config.hooks && config.hooks.stopGate === 'off') return { action: 'allow' };
  if (!isProjectSuiteRepo(repoRoot)) return { action: 'allow' };

  const reasons = [];

  const boardScript = path.join(repoRoot, 'scripts', 'tablero.py');
  if (fs.existsSync(boardScript)) {
    const result = runPython(repoRoot, config, 'scripts/tablero.py', ['--verificar'], 3000);
    if (!result.error && result.status !== 0) {
      reasons.push('tablero.py --verificar reporta el indice desactualizado (corre tablero.py --indice).');
    }
  }

  const archScript = path.join(repoRoot, 'scripts', 'render_arch_html.py');
  const archMd = path.join(repoRoot, 'docs', 'architecture', 'architecture.md');
  const archHtml = path.join(repoRoot, 'docs', 'architecture', 'architecture.html');
  if (fs.existsSync(archScript) && fs.existsSync(archMd) && fs.existsSync(archHtml)) {
    const result = runPython(repoRoot, config, 'scripts/render_arch_html.py', ['--check'], 3000);
    if (!result.error && result.status !== 0) {
      reasons.push('architecture.html esta desincronizado respecto a architecture.md (corre render_arch_html.py).');
    }
  }

  if (reasons.length === 0) return { action: 'allow' };
  const reason = reasons.join(' ');
  const gate = (config && config.hooks && config.hooks.stopGate) || 'warn';
  if (gate === 'block') return { action: 'block', reason };
  return { action: 'warn', reason };
}

module.exports = {
  PROTECTED_SPECS,
  readStdinJson,
  checkSpecWriteGuard,
  runPostEditLint,
  runPostEditGraphSync,
  evaluateStopGate,
};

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

function resolvePythonBin(config) {
  return (config && config.pythonBin) || process.env.PROJECT_SUITE_PYTHON || 'python';
}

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

  const pythonBin = resolvePythonBin(config);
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
  const pythonBin = resolvePythonBin(config);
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

const PROMPT_STOPWORDS = new Set([
  'el', 'la', 'los', 'las', 'un', 'una', 'unos', 'unas', 'uno', 'unos',
  'de', 'del', 'en', 'con', 'por', 'para', 'que', 'como', 'cuando', 'donde',
  'esto', 'esta', 'este', 'estos', 'estas', 'ese', 'esa', 'esos', 'esas',
  'son', 'hay', 'estoy', 'quiero', 'necesito', 'revisa', 'revisar', 'sobre',
  'entre', 'desde', 'hasta', 'tambien', 'también', 'muy', 'mas', 'más',
  'sin', 'sobre', 'segun', 'hacer', 'hace', 'hacerlo',
  'the', 'and', 'for', 'with', 'when', 'where', 'what', 'how', 'this', 'that',
  'these', 'those', 'from', 'into', 'your', 'you', 'are', 'please', 'review',
  'check', 'fix', 'make', 'need', 'want', 'file', 'files', 'code', 'should',
  'would', 'could', 'about', 'there', 'here', 'them', 'then', 'than',
]);

const PROMPT_FILE_EXTS = ['.py', '.tsx', '.ts', '.astro', '.js'];

function extractPromptIdentifiers(promptText) {
  if (typeof promptText !== 'string' || !promptText) return [];
  const found = [];
  const seen = new Set();
  const push = (id) => {
    if (!id || id.length < 3 || seen.has(id) || found.length >= 12) return;
    seen.add(id);
    found.push(id);
  };
  const tokenRe = /[\w./-]+\.(?:py|tsx|ts|astro|js)\b|[A-Za-z_][A-Za-z0-9_]*/g;
  let m;
  while ((m = tokenRe.exec(promptText)) !== null && found.length < 12) {
    const token = m[0];
    const lower = token.toLowerCase();
    if (PROMPT_FILE_EXTS.some((ext) => lower.endsWith(ext)) && token.length >= 3) {
      const base = token.split(/[\\/]/).pop();
      if (base && base.length >= 3 && !PROMPT_STOPWORDS.has(base.toLowerCase())) push(base);
      continue;
    }
    if (token.length < 3) continue;
    if (PROMPT_STOPWORDS.has(lower)) continue;

    const isSnake = /^[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+$/.test(token);
    const isCamel = /^[a-z][A-Za-z0-9]*$/.test(token) && /[a-z][A-Z]/.test(token);
    const isPascal = /^[A-Z][a-z]/.test(token) && /[a-z][A-Z]|[A-Z][a-z]/.test(token.slice(1))
      && !/^[A-Z]+$/.test(token);
    const rest = promptText.slice(m.index + token.length);
    const isCall = /^\s*\(/.test(rest);
    if (isSnake || isCamel || isPascal || isCall) push(token);
  }
  return found.slice(0, 12);
}

function buildPromptGraphContext(repoRoot, promptText, config) {
  const skipped = { ok: true, skipped: true, context: '' };
  // Fast-path AC2: disabled or no identifiers -> no disk access at all.
  if (!config || !config.hooks || config.hooks.promptGraphContext !== true) return skipped;
  const ids = extractPromptIdentifiers(promptText);
  if (ids.length === 0) return skipped;
  if (!repoRoot) return skipped;

  const cachePath = path.join(repoRoot, '.project-suite', 'codegraph-prompt-index.json');
  if (!fs.existsSync(cachePath)) return skipped;

  const rawTimeout = config.hooks && config.hooks.promptGraphContextTimeoutMs;
  const timeoutMs = (typeof rawTimeout === 'number' && Number.isFinite(rawTimeout) && rawTimeout > 0)
    ? rawTimeout
    : 500;
  const start = process.hrtime.bigint();
  const elapsedMs = () => Number(process.hrtime.bigint() - start) / 1e6;
  const fail = (msg) => {
    const oneLine = String(msg).replace(/[\r\n]+/g, ' ').slice(0, 300);
    process.stderr.write(`project-suite: buildPromptGraphContext fallo: ${oneLine}\n`);
    return { ok: false, skipped: false, context: '' };
  };
  const timedOut = () => elapsedMs() > timeoutMs;

  let parsed;
  try {
    parsed = JSON.parse(fs.readFileSync(cachePath, 'utf8'));
  } catch (e) {
    if (e && e.code === 'ENOENT') return skipped;
    return fail(`lectura/JSON invalido en codegraph-prompt-index.json: ${String((e && e.message) || e)}`);
  }
  if (timedOut()) return fail(`timeout (${timeoutMs} ms) leyendo codegraph-prompt-index.json`);

  const byName = parsed && typeof parsed === 'object' ? parsed.byName : null;
  if (!byName || typeof byName !== 'object') {
    return fail('JSON invalido: falta byName en codegraph-prompt-index.json');
  }

  const rows = [];
  const seen = new Set();
  const pushEntries = (entries) => {
    if (!Array.isArray(entries)) return;
    for (const entry of entries) {
      if (rows.length >= 5) return;
      if (!Array.isArray(entry) || entry.length === 0) continue;
      const [name, kind, filePath, lineStart, callersCount] = entry;
      const key = `${name}@${filePath}:${lineStart}`;
      if (seen.has(key)) continue;
      seen.add(key);
      rows.push({
        name: name || '?',
        kind: kind || 'symbol',
        file_path: filePath || '',
        line_start: lineStart,
        callers_count: typeof callersCount === 'number' ? callersCount : (callersCount || 0),
      });
    }
  };

  // Exact O(1) matches first.
  for (const id of ids) {
    if (rows.length >= 5) break;
    pushEntries(byName[String(id).toLowerCase()]);
  }
  if (timedOut()) return fail(`timeout (${timeoutMs} ms) buscando en codegraph-prompt-index.json`);

  // Prefix search only if exact matches did not fill the budget.
  if (rows.length < 5) {
    const keys = Object.keys(byName);
    const lowers = ids.map((id) => String(id).toLowerCase());
    for (let i = 0; i < keys.length && rows.length < 5; i++) {
      if (i % 256 === 0 && timedOut()) {
        return fail(`timeout (${timeoutMs} ms) buscando por prefijo en codegraph-prompt-index.json`);
      }
      const key = keys[i];
      const lowerKey = key.toLowerCase();
      if (lowers.some((lower) => lowerKey.startsWith(lower))) pushEntries(byName[key]);
    }
    if (timedOut()) return fail(`timeout (${timeoutMs} ms) buscando por prefijo en codegraph-prompt-index.json`);
  }

  if (rows.length === 0) return { ok: true, skipped: false, context: '' };

  const lines = ['[project-suite-ctx]'];
  for (const row of rows.slice(0, 5)) {
    const location = row.file_path
      ? `${row.file_path}${row.line_start !== undefined && row.line_start !== null && row.line_start !== '' ? `:${row.line_start}` : ''}`
      : String(row.line_start || '');
    lines.push(`- ${row.name} (${row.kind}) @ ${location} — callers: ${row.callers_count}`);
  }
  let context = lines.join('\n');
  if (context.length > 1500) {
    const cut = context.slice(0, 1500);
    const lastNl = cut.lastIndexOf('\n');
    context = lastNl > '[project-suite-ctx]'.length ? cut.slice(0, lastNl) : cut;
  }
  return { ok: true, skipped: false, context };
}

module.exports = {
  PROTECTED_SPECS,
  readStdinJson,
  checkSpecWriteGuard,
  runPostEditLint,
  runPostEditGraphSync,
  evaluateStopGate,
  extractPromptIdentifiers,
  buildPromptGraphContext,
  resolvePythonBin,
};

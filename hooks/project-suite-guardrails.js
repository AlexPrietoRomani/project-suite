#!/usr/bin/env node
// project-suite — shared guardrails for every harness (Node stdlib only).
//
// Three checks, one implementation each, reused by the Claude Code hooks,
// the Antigravity hook and the OpenCode plugin:
//   - checkSpecWriteGuard: block edits to the specs after planning.
//   - runPostEditLint: fast lint of the file just written.
//   - evaluateStopGate: warn/block when the board or architecture drifted.
// Both also refresh docs/index.html in the background (refreshDocsViewer).

const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn, spawnSync } = require('child_process');
const { hasPlan, isProjectSuiteRepo, mainCheckout } = require('./project-suite-config');

const PROTECTED_SPECS = [
  'docs/description_proyecto.md',
  'docs/architecture/architecture.md',
  'docs/db/diseno_db.md',
];

// Opened by especificar and /nueva-fase once the user approved the change; the content is the reason.
const SPEC_PERMIT = '.project-suite/permiso-specs';
const SPEC_PERMIT_MS = 2 * 60 * 60 * 1000;

const SPEC_GUARD_REASON =
  'Spec protegida tras planificacion. Si el usuario ya aprobo este cambio, escribe el motivo en ' +
  `${SPEC_PERMIT} (raiz de este checkout; vale 2 horas) y repite la edicion. Si no, planifica primero con /nueva-fase.`;

function hasSpecPermit(repoRoot) {
  try {
    const stat = fs.statSync(path.join(repoRoot, SPEC_PERMIT));
    return stat.size > 0 && Date.now() - stat.mtimeMs < SPEC_PERMIT_MS;
  } catch (e) {
    return false;
  }
}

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
  if (!hasPlan(repoRoot)) return { allowed: true };
  if (config && config.hooks && config.hooks.protectSpecs === false) return { allowed: true };
  if (env && env.PROJECT_SUITE_ALLOW_SPEC_EDIT === '1') return { allowed: true };

  const relative = toRelativePosix(repoRoot, filePath);
  // Windows and macOS open DOCS/Architecture.md as the same file.
  const same = process.platform === 'linux' ? relative : relative.toLowerCase();
  if (PROTECTED_SPECS.includes(same) && !hasSpecPermit(repoRoot)) {
    return { allowed: false, reason: SPEC_GUARD_REASON };
  }
  return { allowed: true };
}

const PLAN_FILE_RE = /(?:^|\/)docs\/(?:plan|task)\/.+\.md$/;
const MAX_BACKUPS = 20;

// Plan and board are usually gitignored, so an edit would erase their only copy.
// Same layout as respaldar() in scripts/locks.py. Never blocks the edit.
function backupPlanFile(repoRoot, filePath) {
  try {
    if (!repoRoot || !filePath || !isProjectSuiteRepo(repoRoot)) return null;
    const relative = toRelativePosix(repoRoot, filePath);
    const absolute = path.resolve(repoRoot, filePath);
    if (!isInside(repoRoot, filePath) || !PLAN_FILE_RE.test(relative) || !fs.existsSync(absolute)) return null;
    const dir = path.join(repoRoot, '.project-suite', 'respaldos', relative.replace(/\//g, '__'));
    fs.mkdirSync(dir, { recursive: true });
    const ignore = path.join(dir, '..', '.gitignore'); // some repos version .project-suite/
    if (!fs.existsSync(ignore)) fs.writeFileSync(ignore, '*\n');
    const previous = fs.readdirSync(dir).filter((name) => name.endsWith('.bak')).sort();
    const content = fs.readFileSync(absolute);
    const last = previous.length ? path.join(dir, previous[previous.length - 1]) : null;
    if (last && fs.readFileSync(last).equals(content)) return last;
    const target = path.join(dir, `${Date.now()}.bak`);
    fs.writeFileSync(target, content);
    for (const old of previous.slice(0, Math.max(0, previous.length + 1 - MAX_BACKUPS))) {
      fs.unlinkSync(path.join(dir, old));
    }
    return target;
  } catch (e) {
    process.stderr.write(`project-suite: no se pudo respaldar ${filePath}: ${String((e && e.message) || e)}\n`);
    return null;
  }
}

function isInside(repoRoot, filePath) {
  const relative = path.relative(repoRoot, path.resolve(repoRoot, filePath));
  return Boolean(relative) && !relative.startsWith('..') && !path.isAbsolute(relative);
}

function ruffFindings(args, options) {
  const result = spawnSync('ruff', ['check', '--no-fix', '--output-format=json', ...args], {
    timeout: 5000, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024, ...options,
  });
  if (result.error && result.error.code === 'ENOENT') return { skipped: true };
  if (result.error) return { error: String(result.error.message || result.error) };
  try {
    return { items: JSON.parse(result.stdout) };
  } catch (e) {
    return { error: `${result.stdout || ''}${result.stderr || ''}`.trim() || `exit ${result.status}` };
  }
}

// Reports only what this change introduced: findings of the file on disk minus
// those the committed version already had. Without a committed version, all of them.
function runRuffOnChange(absolute, repoRoot) {
  const now = ruffFindings([absolute], { cwd: repoRoot });
  if (now.skipped) return { ok: true, skipped: true };
  if (now.error) return { ok: false, tool: 'ruff', output: now.error.slice(0, 1500) };
  if (now.items.length === 0) return { ok: true };

  const key = (item) => `${item.code}|${item.message}`;
  const known = new Map();
  const committed = spawnSync('git', ['show', `HEAD:./${path.basename(absolute)}`], {
    cwd: path.dirname(absolute), timeout: 5000, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024,
  });
  if (!committed.error && committed.status === 0) {
    const before = ruffFindings(['--stdin-filename', absolute, '-'], { cwd: repoRoot, input: committed.stdout });
    for (const item of before.items || []) known.set(key(item), (known.get(key(item)) || 0) + 1);
  }
  const fresh = now.items.filter((item) => {
    const left = known.get(key(item)) || 0;
    if (left > 0) known.set(key(item), left - 1);
    return left === 0;
  });
  if (fresh.length === 0) return { ok: true };
  const output = fresh
    .map((item) => `${path.basename(absolute)}:${item.location ? item.location.row : '?'} ${item.code || 'sintaxis'} ${item.message}`)
    .join('\n');
  return { ok: false, tool: 'ruff', output: output.slice(0, 1500) };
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

function resolvePythonBin(config, repoRoot) {
  const pythonBin = (config && config.pythonBin) || process.env.PROJECT_SUITE_PYTHON || 'python';
  // A relative venv is not copied to worktrees: use the main checkout's.
  if (repoRoot && /[\\/]/.test(pythonBin) && !path.isAbsolute(pythonBin) && !fs.existsSync(path.join(repoRoot, pythonBin))) {
    const main = mainCheckout(repoRoot);
    if (main && fs.existsSync(path.join(main, pythonBin))) return path.join(main, pythonBin);
  }
  return pythonBin;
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

  const pythonBin = resolvePythonBin(config, repoRoot);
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
  // Fuera del repo, o en un repo que no usa project-suite, no hay nada que vigilar.
  if (!repoRoot || !filePath || !isInside(repoRoot, filePath)) return { ok: true, skipped: true };
  const main = mainCheckout(repoRoot);
  if (!isProjectSuiteRepo(repoRoot) && !(main && isProjectSuiteRepo(main))) return { ok: true, skipped: true };

  // Grafo vivo: independiente del lint (su opt-in es la db); nunca rompe el hook.
  try {
    runPostEditGraphSync(repoRoot, filePath, config, runner);
  } catch (e) {
    process.stderr.write(`project-suite: runPostEditGraphSync fallo: ${String((e && e.message) || e)}\n`);
  }
  if (/\.(md|sql)$/i.test(filePath)) refreshDocsViewer(repoRoot, config);
  if (!config || !config.hooks || config.hooks.postEditLint === false) {
    return { ok: true, skipped: true };
  }

  const absolute = path.isAbsolute(filePath) ? filePath : path.resolve(repoRoot, filePath);
  if (!fs.existsSync(absolute)) return { ok: true, skipped: true };

  const ext = path.extname(absolute).toLowerCase();
  if (ext === '.py') {
    return runRuffOnChange(absolute, repoRoot);
  }
  if (ext === '.rs' && fs.existsSync(path.join(repoRoot, 'Cargo.toml'))) {
    return runLinter('cargo', ['clippy', '--message-format=short', '--quiet'], repoRoot, 8000);
  }
  return { ok: true, skipped: true };
}

const PLUGIN_SCRIPTS = path.join(__dirname, '..', 'scripts');

// The repo's own copy of a script, else the plugin's; null when neither ships it
// (the npm package has no scripts/).
function resolveScript(repoRoot, name) {
  return [path.join(repoRoot, 'scripts', name), path.join(PLUGIN_SCRIPTS, name)]
    .find((candidate) => fs.existsSync(candidate)) || null;
}

// How to call the board here: { args, custom } or null. `boardTool` wins when it
// points at something real; a stale default path falls through to the plugin.
function resolveBoardTool(repoRoot, config) {
  const tool = ((config && config.boardTool) || '').trim();
  if (tool.startsWith('-m ')) return { args: tool.split(/\s+/), custom: true };
  if (tool && fs.existsSync(path.resolve(repoRoot, tool))) {
    return { args: [path.resolve(repoRoot, tool)], custom: path.basename(tool) !== 'tablero.py' };
  }
  const script = resolveScript(repoRoot, 'tablero.py');
  return script ? { args: [script], custom: false } : null;
}

function runPython(repoRoot, config, args, timeout) {
  const options = { cwd: repoRoot, timeout, encoding: 'utf8' };
  const pythonBin = resolvePythonBin(config, repoRoot);
  const result = spawnSync(pythonBin, args, options);
  // macOS and many Linux only ship python3.
  if (result.error && result.error.code === 'ENOENT' && pythonBin === 'python' && process.platform !== 'win32') {
    return spawnSync('python3', args, options);
  }
  return result;
}

// Windows: a detached process has no console, so python.exe from a venv opens a visible one when it starts
// the real Python. pythonw.exe never does. Without `detached`, Node kills the child when the hook exits.
function windowlessPython(bin, repoRoot) {
  if (process.platform !== 'win32') return bin;
  const quiet = bin.replace(/(^|[\\/])python3?(\.exe)?$/i, '$1pythonw.exe');
  return /[\\/]/.test(quiet) && !fs.existsSync(path.resolve(repoRoot, quiet)) ? bin : quiet;
}

// Rebuilds docs/index.html in a detached process, so neither the edit nor the stop waits for it.
// Only where the repo already has the viewer: creating it is the user's call. The script itself decides
// whether anything changed and allows one run at a time. Returns what the previous run complained about.
function refreshDocsViewer(repoRoot, config, launch = spawn) {
  try {
    const page = fs.openSync(path.join(repoRoot, 'docs', 'index.html'), 'r');
    const head = Buffer.alloc(400);
    try {
      fs.readSync(page, head, 0, head.length, 0);
    } finally {
      fs.closeSync(page);
    }
    const script = resolveScript(repoRoot, 'render_docs.py');
    if (!script || !head.toString('utf8').includes('generado por render_docs.py')) return '';

    const key = crypto.createHash('sha1').update(path.resolve(repoRoot)).digest('hex').slice(0, 16);
    const logFile = path.join(os.tmpdir(), `project-suite-visor-${key}.log`);
    let previous = '';
    try {
      previous = fs.readFileSync(logFile, 'utf8').replace(/\0/g, '').trim();
    } catch (e) { /* first run */ }
    const start = (bin) => {
      const log = fs.openSync(logFile, 'w');
      const child = launch(bin, [script, '--root', repoRoot, '--fondo'], {
        cwd: repoRoot, detached: true, windowsHide: true, stdio: ['ignore', 'ignore', log],
      });
      fs.closeSync(log); // the child keeps its own copy
      child.on('error', (error) => {
        if (error.code === 'ENOENT' && bin === 'python' && process.platform !== 'win32') return start('python3');
        if (error.code === 'ENOENT' && bin !== python) return start(python); // no pythonw in PATH
        try {
          fs.writeFileSync(logFile, `${error.message}. Revisa pythonBin en .project-suite/config.json.`);
        } catch (e) { /* nothing else to tell */ }
        return undefined;
      });
      child.unref();
    };
    const python = resolvePythonBin(config, repoRoot);
    start(windowlessPython(python, repoRoot));
    return previous.split(/\r?\n/).pop().slice(0, 300);
  } catch (e) {
    return ''; // no viewer here, or no temp folder: the hook goes on
  }
}

function evaluateStopGate(repoRoot, config, alreadyContinued = false) {
  if (alreadyContinued === true) return { action: 'allow' };
  if (!isProjectSuiteRepo(repoRoot)) return { action: 'allow' };
  // Also catches .md files changed outside the agent: git pull, another editor.
  const viewerError = refreshDocsViewer(repoRoot, config);
  if (config && config.hooks && config.hooks.stopGate === 'off') return { action: 'allow' };

  const reasons = [];
  let unchecked = '';
  const note = (result) => {
    if (!result.error || result.error.code !== 'ENOENT') return;
    unchecked = `No se pudo comprobar el tablero ni la arquitectura: ${result.error.message}. ` +
      'Revisa pythonBin en .project-suite/config.json.';
  };

  const board = resolveBoardTool(repoRoot, config);
  const hasBoard = fs.existsSync(path.join(repoRoot, 'docs', 'task')) ||
    fs.existsSync(path.join(repoRoot, 'scripts', 'tablero.py'));
  if (board && hasBoard) {
    const result = runPython(repoRoot, config, [...board.args, '--verificar'], 3000);
    note(result);
    // 3 = nothing to verify; 2 = a custom boardTool without --verificar.
    if (!result.error && result.status !== null && ![0, 2, 3].includes(result.status)) {
      reasons.push(board.custom
        ? `${board.args.join(' ')} --verificar reporta el indice desactualizado.`
        : 'tablero.py --verificar reporta el indice desactualizado (corre tablero.py --indice).');
    }
  }

  const archScript = resolveScript(repoRoot, 'render_arch_html.py');
  const archMd = path.join(repoRoot, 'docs', 'architecture', 'architecture.md');
  const archHtml = path.join(repoRoot, 'docs', 'architecture', 'architecture.html');
  if (archScript && fs.existsSync(archMd) && fs.existsSync(archHtml)) {
    const result = runPython(repoRoot, config, [archScript, archMd, '-o', archHtml, '--check'], 3000);
    note(result);
    if (!result.error && result.status !== 0) {
      reasons.push('architecture.html esta desincronizado respecto a architecture.md (corre render_arch_html.py).');
    }
  }

  if (viewerError) {
    unchecked = `${unchecked} docs/index.html no se pudo actualizar: ${viewerError}`.trim();
  }
  if (reasons.length === 0) return unchecked ? { action: 'warn', reason: unchecked } : { action: 'allow' };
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
  // Messages from other sessions and app events are not the user asking about code.
  if (/<(?:cross-session-message|side-sessions-event|task-notification|ci-monitor-event)\b/.test(promptText)) return [];
  promptText = promptText.replace(/<system-reminder\b[\s\S]*?<\/system-reminder[^>]*>/g, ' ');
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
    // Attached parenthesis only: "listo (ver PR)" is prose, and so is "archivo(s)".
    const isCall = /^\((?!(?:s|es|a|as|n)\))/.test(rest);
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
    // Short names match half the repo by prefix ("uso" -> usoDe, usoTotal...).
    const lowers = ids.map((id) => String(id).toLowerCase()).filter((id) => id.length >= 6);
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
  backupPlanFile,
  resolveScript,
  resolveBoardTool,
  runPostEditLint,
  runPostEditGraphSync,
  evaluateStopGate,
  refreshDocsViewer,
  extractPromptIdentifiers,
  buildPromptGraphContext,
  resolvePythonBin,
};

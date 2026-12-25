#!/usr/bin/env node
// project-suite — shared runtime helpers: mode-file self-healing and the
// single stdout write both Claude Code entrypoints use to emit hook context.

const fs = require('fs');
const path = require('path');
const {
  getModePath,
  isProjectSuiteRepo,
  findRepoRoot,
  normalizeMode,
  mainCheckout,
  readStateFile,
  getMode,
  getTrack,
  getToolsConfig,
  DEFAULT_MODE,
} = require('./project-suite-config');
const { DELEGACION_TOTAL_TEXT, buildStateBlock } = require('./project-suite-instructions');
const { resolveBoardTool, resolvePythonBin } = require('./project-suite-guardrails');

const PLUGIN_SCRIPTS = path.join(__dirname, '..', 'scripts');
const MAX_RULES_CHARS = 4000;
const MAX_PENDING = 8;

function ensureModeFile(repoRoot) {
  const root = repoRoot || findRepoRoot();
  const modePath = getModePath(root);
  if (fs.existsSync(modePath)) {
    let currentMode = null;
    try {
      currentMode = normalizeMode(fs.readFileSync(modePath, 'utf8'));
    } catch (e) {
      // unreadable — treat as malformed/missing and fall through to repair
    }
    if (currentMode) return false;
  }
  if (!isProjectSuiteRepo(root)) return false;
  try {
    fs.mkdirSync(path.dirname(modePath), { recursive: true });
    fs.writeFileSync(modePath, DEFAULT_MODE);
  } catch (e) {
    return false;
  }
  return true;
}

// What this repo really has, so the reminder names nothing that does not exist.
function describeRepo(repoRoot, config) {
  const has = (...parts) => fs.existsSync(path.join(repoRoot, ...parts));
  const tool = has('docs', 'task') || has('docs', 'plan') ? resolveBoardTool(repoRoot, config) : null;
  const args = tool ? tool.args.map((a) => (/\s/.test(a) ? `"${a}"` : a)) : [];
  const python = resolvePythonBin(config, repoRoot);
  const main = tool ? null : mainCheckout(repoRoot);
  const mainHasPlan = main && ['task', 'plan'].some((dir) => fs.existsSync(path.join(main, 'docs', dir)));
  return {
    planIn: mainHasPlan ? main : '',
    board: tool ? [/\s/.test(python) && fs.existsSync(python) ? `"${python}"` : python, ...args].join(' ') : '',
    boardCustom: Boolean(tool && tool.custom),
    specs: [
      has('docs', 'architecture', 'architecture.md') && 'architecture.md',
      has('docs', 'db', 'diseno_db.md') && 'diseno_db.md',
    ].filter(Boolean),
  };
}

// The same rules, naming only what this repo has. `repo` comes from
// describeRepo(): { board, boardCustom, planIn, specs: [...] }.
function adaptText(mode, repo) {
  if (mode === 'off') return '';
  const board = repo.board
    ? 'Tablero: `' + repo.board + '`' +
      (repo.boardCustom ? '; al cerrar Sub fase regenera su índice.' : ' (--rutas; --indice al cerrar Sub fase; --sync en worktree /fase).')
    : repo.planIn
      ? 'El plan y el tablero están en el repo principal (' + repo.planIn + '), no en esta worktree.'
      : 'Este repo no tiene plan ni tablero: no los busques ni los crees sin que te lo pidan.';
  const specs = repo.specs.join(' o ');

  if (mode === 'relajado') {
    return 'MODO RELAJADO (project-suite) — ' +
      (repo.board ? 'en cambios grandes considera /project-suite:nueva-fase; al cerrar\nTareas corre verificar-dod cuando puedas. ' : '') +
      'Usa semantic-commit y pull-request.\n' + board +
      (specs ? '\nRevisa ' + specs + ' periódicamente, no en cada commit.' : '');
  }
  const audit = specs ? ' Si tocas ' + specs + ': auditar-coherencia antes del commit.' : '';
  if (mode === 'delegacion-total') {
    return DELEGACION_TOTAL_TEXT + '\n' +
      '[X] solo con verificar-dod en verde. ' + board + audit + '\n' +
      'Bloqueo: skill bitacora. N2 tampoco redacta: delega en N3, revisa y commitea.';
  }
  return 'MODO ESTRICTO (project-suite) — ' +
    (repo.board ? 'cambio nuevo: /project-suite:nueva-fase antes de codificar.\n[X] solo con verificar-dod en verde. ' : 'verificar-dod en verde antes de dar algo por cerrado.\n') +
    board + '\nsemantic-commit / pull-request.' + audit + ' Bloqueo: skill bitacora.';
}

// Skills say `python scripts/X.py`, but only this plugin's checkout has them there.
function scriptsNote(repoRoot) {
  if (!fs.existsSync(path.join(PLUGIN_SCRIPTS, 'tablero.py'))) return '';
  const has = (name) => fs.existsSync(path.join(repoRoot, 'scripts', name));
  if (['tablero.py', 'mutar.py', 'verificar_dod.py'].every(has)) return '';
  return `Si una skill dice \`python scripts/X.py\` y el repo no lo tiene, está en \`${PLUGIN_SCRIPTS}\`; córrelo desde el repo. ` +
    'Útiles: mutar.py, verificar_dod.py --atribuir-rojos, locks.py --global.';
}

function rulesNote(repoRoot) {
  const text = readStateFile(repoRoot, 'reglas.md').trim();
  if (!text) return '';
  const cut = text.length > MAX_RULES_CHARS
    ? text.slice(0, MAX_RULES_CHARS) + '\n[recortado: lee .project-suite/reglas.md completo]'
    : text;
  return 'Reglas de este repo (.project-suite/reglas.md):\n' + cut;
}

// Open items of .project-suite/pendientes.md: `- [ ] 2026-01-31 — texto` (date optional).
function pendingNote(repoRoot, now = new Date()) {
  const pad = (n) => String(n).padStart(2, '0');
  const today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  const items = [];
  for (const [index, line] of readStateFile(repoRoot, 'pendientes.md').split(/\r?\n/).entries()) {
    const match = line.match(/^\s*[-*] \[ \] (?:(\d{4}-\d{2}-\d{2})[\s:—-]*)?(.+)$/);
    if (!match) continue;
    const text = match[2].trim();
    const cut = text.length > 200 ? `${text.slice(0, 200)}… [sigue en pendientes.md:${index + 1}]` : text;
    items.push({ date: match[1] || '', text: cut });
  }
  if (items.length === 0) return '';
  items.sort((a, b) => (a.date || '9999').localeCompare(b.date || '9999'));
  const lines = items.slice(0, MAX_PENDING).map(({ date, text }) => {
    const label = !date ? '' : date < today ? `VENCIDO ${date}: ` : date === today ? 'VENCE HOY: ' : `${date}: `;
    return `- ${label}${text}`;
  });
  if (items.length > MAX_PENDING) lines.push(`- (y ${items.length - MAX_PENDING} más)`);
  return 'Pendientes (.project-suite/pendientes.md; avisa al usuario de lo vencido):\n' + lines.join('\n');
}

function usesProjectSuite(repoRoot) {
  const main = mainCheckout(repoRoot);
  return isProjectSuiteRepo(repoRoot) || Boolean(main && isProjectSuiteRepo(main));
}

function modeIsOff(repoRoot) {
  const env = normalizeMode(process.env.PROJECT_SUITE_MODE);
  return (env || normalizeMode(readStateFile(repoRoot, 'mode'))) === 'off';
}

const joinNotes = (...notes) => notes.filter(Boolean).join('\n---\n');

// Everything a main session gets at start; '' outside project-suite or in 'off'.
function buildSessionText(repoRoot, track = getTrack(repoRoot)) {
  if (!usesProjectSuite(repoRoot) || modeIsOff(repoRoot)) return '';
  const config = getToolsConfig(repoRoot);
  // A worktree without its own state gets the notes, not a mode nobody chose there.
  const reminder = isProjectSuiteRepo(repoRoot)
    ? adaptText(getMode(repoRoot), describeRepo(repoRoot, config)) + buildStateBlock(track, { ...config, boardTool: '' })
    : '';
  return joinNotes(reminder, scriptsNote(repoRoot), rulesNote(repoRoot), pendingNote(repoRoot));
}

// Worktrees share the repo's .git/config: one rehearsal identity there signs everyone's commits.
const GIT_IDENTITY_TEXT =
  'Nunca `git config` en una worktree: cambia la identidad de todo el repo. En ensayos, `git -c user.email=… <comando>`.';

// Subagents get the repo rules and where the scripts are, not the orchestrator's mode.
function buildSubagentText(repoRoot) {
  if (!usesProjectSuite(repoRoot) || modeIsOff(repoRoot)) return '';
  return joinNotes(GIT_IDENTITY_TEXT, scriptsNote(repoRoot), rulesNote(repoRoot));
}

function writeHookOutput(context) {
  process.stdout.write(context || '');
}

module.exports = {
  ensureModeFile,
  pendingNote,
  buildSessionText,
  buildSubagentText,
  usesProjectSuite,
  modeIsOff,
  writeHookOutput,
};

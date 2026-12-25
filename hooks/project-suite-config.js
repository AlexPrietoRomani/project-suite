#!/usr/bin/env node
// project-suite — shared configuration resolver
//
// Resolution order for the active mode:
//   1. PROJECT_SUITE_MODE environment variable (session override)
//   2. <repo-root>/.project-suite/mode (persisted per-repo state)
//   3. 'estricto' (default)
//
// Repo-root resolution: prefer CLAUDE_PROJECT_DIR (Claude Code sets this for
// hooks); otherwise walk up from cwd looking for a .git directory; otherwise
// fall back to the start dir itself.

const fs = require('fs');
const path = require('path');

const DEFAULT_MODE = 'estricto';
const VALID_MODES = ['estricto', 'relajado', 'delegacion-total', 'off'];

function normalizeMode(mode) {
  if (typeof mode !== 'string') return null;
  const normalized = mode.trim().toLowerCase();
  return VALID_MODES.includes(normalized) ? normalized : null;
}

function findRepoRoot(startDir) {
  if (process.env.CLAUDE_PROJECT_DIR) return process.env.CLAUDE_PROJECT_DIR;
  let dir = startDir || process.cwd();
  while (true) {
    if (fs.existsSync(path.join(dir, '.git'))) return dir;
    const parent = path.dirname(dir);
    if (parent === dir) return startDir || process.cwd();
    dir = parent;
  }
}

function getModeDir(repoRoot) {
  return path.join(repoRoot || findRepoRoot(), '.project-suite');
}

function getModePath(repoRoot) {
  return path.join(getModeDir(repoRoot), 'mode');
}

function getTrackPath(repoRoot) {
  return path.join(getModeDir(repoRoot), 'track');
}

// The active track, or null. The full resolution (flat layout, single track,
// several tracks) lives in scripts/tablero.py — one implementation only. Here we
// just read the file so the mode message can name it.
function getTrack(repoRoot) {
  try {
    const value = fs.readFileSync(getTrackPath(repoRoot), 'utf8').trim();
    return value || null;
  } catch (e) {
    return null;
  }
}

// A plan in docs/plan/ or, with several tracks, in docs/plan/<track>/.
function hasPlan(repoRoot) {
  const base = path.join(repoRoot, 'docs', 'plan');
  if (fs.existsSync(path.join(base, 'plan_maestro.md'))) return true;
  try {
    return fs.readdirSync(base).some((name) => fs.existsSync(path.join(base, name, 'plan_maestro.md')));
  } catch (e) {
    return false;
  }
}

function isProjectSuiteRepo(repoRoot) {
  const root = repoRoot || findRepoRoot();
  return fs.existsSync(getModeDir(root)) || hasPlan(root);
}

function isInside(root, target) {
  const relative = path.relative(root, target);
  return !relative || (!relative.startsWith('..') && !path.isAbsolute(relative));
}

// The checkout that owns the edited file: with /fase worktrees it is not always the session's.
function repoRootForFile(filePath, repoRoot, cwd) {
  if (!filePath) return repoRoot;
  const absolute = path.resolve(cwd || repoRoot, filePath);
  let dir = path.dirname(absolute);
  while (!fs.existsSync(path.join(dir, '.git'))) {
    const parent = path.dirname(dir);
    if (parent === dir) return repoRoot;
    dir = parent;
  }
  // The project may be a subfolder of that repo.
  return isInside(dir, path.resolve(repoRoot)) && isInside(path.resolve(repoRoot), absolute) ? repoRoot : dir;
}

// The checkout a linked worktree belongs to, or null when repoRoot is not one.
// .project-suite/ is gitignored, so worktrees do not carry it.
function mainCheckout(repoRoot) {
  try {
    const gitFile = path.join(repoRoot, '.git');
    if (!fs.statSync(gitFile).isFile()) return null;
    const match = fs.readFileSync(gitFile, 'utf8').match(/^gitdir:\s*(.+)$/m);
    if (!match) return null;
    const gitDir = path.resolve(repoRoot, match[1].trim());
    const worktrees = path.dirname(gitDir);
    if (path.basename(worktrees) !== 'worktrees' || path.basename(path.dirname(worktrees)) !== '.git') return null;
    return path.dirname(path.dirname(worktrees));
  } catch (e) {
    return null;
  }
}

// A .project-suite/ text file, falling back to the main checkout in a worktree.
function readStateFile(repoRoot, name) {
  for (const root of [repoRoot, mainCheckout(repoRoot)]) {
    if (!root) continue;
    try {
      return fs.readFileSync(path.join(getModeDir(root), name), 'utf8').replace(/^\uFEFF/, '');
    } catch (e) {
      // missing here — try the next checkout
    }
  }
  return '';
}

function getMode(repoRoot) {
  const envMode = normalizeMode(process.env.PROJECT_SUITE_MODE);
  if (envMode) return envMode;

  try {
    const fileMode = normalizeMode(fs.readFileSync(getModePath(repoRoot), 'utf8'));
    if (fileMode) return fileMode;
  } catch (e) {
    // file doesn't exist or is unreadable — fall through to default
  }

  return DEFAULT_MODE;
}

function setMode(mode, repoRoot) {
  const normalized = normalizeMode(mode);
  if (!normalized) return null;
  const modePath = getModePath(repoRoot);
  try {
    fs.mkdirSync(path.dirname(modePath), { recursive: true });
    fs.writeFileSync(modePath, normalized);
  } catch (e) {
    return null;
  }
  return normalized;
}

//
// Orchestration config (.project-suite/orchestration.json) — 3-tier
// model presets (Orchestrator -> Specialist -> Executor), repo
// visibility and topology resolution (Fase 11).
//

const VALID_VISIBILITIES = ['private', 'public'];
const VALID_TOPOLOGIES = ['single-agent', 'multi-agent-orca', 'multi-agent-bridge'];

const MODEL_PRESETS = {
  claude: {
    orchestrator: 'opus',
    specialist: 'sonnet',
    executor: 'haiku',
  },
  codex: {
    orchestrator: 'sol',
    specialist: 'terra',
    executor: 'luna',
  },
  antigravity: {
    orchestrator: 'neon',
    specialist: 'helium',
    executor: 'flash',
  },
  opencode: {
    orchestrator: 'primary',
    specialist: 'specialist',
    executor: 'small_model',
  },
};

const DEFAULT_SPECIALISTS = ['front', 'back', 'db', 'qa', 'docs', 'plugin'];
const PARALLEL_SUFFIX = '-2';

function getOrchestrationPath(repoRoot) {
  return path.join(getModeDir(repoRoot), 'orchestration.json');
}

function isOrcaEnvironment(env = process.env) {
  return Boolean(
    env.ORCA_PANE_KEY || env.ORCA_SERVER_PORT || env.ORCA_WORKSPACE_ID
  );
}

function resolveDefaultTopology(visibility, env = process.env) {
  if (visibility === 'private') return 'single-agent';
  if (visibility === 'public') {
    return isOrcaEnvironment(env) ? 'multi-agent-orca' : 'single-agent';
  }
  return 'single-agent';
}

// opencode borrows a concrete provider's preset when its provider is known.
function resolveModelPresetName(agent, provider) {
  if (agent === 'opencode') {
    if (provider === 'anthropic') return 'claude';
    if (provider === 'openai') return 'codex';
    if (provider === 'google') return 'antigravity';
  }
  return MODEL_PRESETS[agent] ? agent : 'claude';
}

function getModelPreset(agent, provider = null) {
  const presetName = resolveModelPresetName(agent, provider);
  const preset = MODEL_PRESETS[presetName] || MODEL_PRESETS.claude;
  return { ...preset };
}

function buildDefaultOrchestrationConfig(repoRoot, env = process.env) {
  const agent = 'claude';
  const visibility = 'private';
  return {
    visibility,
    agent,
    topology: resolveDefaultTopology(visibility, env),
    models: getModelPreset(agent),
    specialists: [...DEFAULT_SPECIALISTS],
    reuseSpecialists: true,
    parallelSuffix: PARALLEL_SUFFIX,
  };
}

function readOrchestrationFile(repoRoot) {
  try {
    return JSON.parse(fs.readFileSync(getOrchestrationPath(repoRoot), 'utf8'));
  } catch (e) {
    return null;
  }
}

function normalizeAgent(agent) {
  if (typeof agent !== 'string') return null;
  const normalized = agent.trim().toLowerCase();
  return MODEL_PRESETS[normalized] ? normalized : null;
}

function getOrchestrationConfig(repoRoot, env = process.env) {
  const defaults = buildDefaultOrchestrationConfig(repoRoot, env);
  const fileConfig = readOrchestrationFile(repoRoot);
  if (!fileConfig || typeof fileConfig !== 'object') return defaults;

  const merged = { ...defaults, ...fileConfig };

  merged.visibility = VALID_VISIBILITIES.includes(merged.visibility)
    ? merged.visibility
    : defaults.visibility;
  merged.agent = normalizeAgent(merged.agent) || defaults.agent;

  if (fileConfig.topology === undefined) {
    merged.topology = resolveDefaultTopology(merged.visibility, env);
  } else if (!VALID_TOPOLOGIES.includes(merged.topology)) {
    merged.topology = resolveDefaultTopology(merged.visibility, env);
  }

  if (fileConfig.models === undefined) {
    merged.models = getModelPreset(merged.agent, merged.provider);
  }

  const specialists = fileConfig.specialists;
  if (!Array.isArray(specialists) || specialists.length === 0) {
    merged.specialists = [...DEFAULT_SPECIALISTS];
  }
  if (typeof merged.reuseSpecialists !== 'boolean') {
    merged.reuseSpecialists = defaults.reuseSpecialists;
  }
  if (typeof merged.parallelSuffix !== 'string') {
    merged.parallelSuffix = defaults.parallelSuffix;
  }

  return merged;
}

function setOrchestrationConfig(partialConfig, repoRoot, env = process.env) {
  if (!partialConfig || typeof partialConfig !== 'object') return null;
  const current = getOrchestrationConfig(repoRoot, env);
  const merged = { ...current, ...partialConfig };

  // Recompute dependent fields only when they were not given explicitly.
  if (
    partialConfig.topology === undefined &&
    partialConfig.visibility !== undefined
  ) {
    merged.topology = resolveDefaultTopology(merged.visibility, env);
  }
  if (
    partialConfig.models === undefined &&
    (partialConfig.agent !== undefined || partialConfig.provider !== undefined)
  ) {
    merged.models = getModelPreset(merged.agent, merged.provider);
  }

  const configPath = getOrchestrationPath(repoRoot);
  try {
    fs.mkdirSync(path.dirname(configPath), { recursive: true });
    fs.writeFileSync(configPath, JSON.stringify(merged, null, 2) + '\n');
  } catch (e) {
    return null;
  }
  return merged;
}

const VALID_STOP_GATES = ['off', 'warn', 'block'];
const VALID_MEMORY_SCOPES = ['local', 'global', 'both'];
const VALID_GRAPH_SCOPES = ['local', 'global'];

const DEFAULT_TOOLS_CONFIG = {
  pythonBin: 'python',
  boardTool: 'scripts/tablero.py',
  baseBranch: 'main',
  protectedBranches: ['main', 'master', 'integracion', 'develop'],
  uiSdk: false,
  executorExterno: null,
  hooks: { protectSpecs: true, postEditLint: true, stopGate: 'warn', promptGraphContext: false, promptGraphContextTimeoutMs: 500 },
  memory: { scope: 'local', graphScope: 'local' },
};

const UNSAFE_TOOL_CHARS_RE = /[\r\n;`]|&&|\|\|/;

function getToolsConfigPath(repoRoot) {
  return path.join(getModeDir(repoRoot), 'config.json');
}

function sanitizeToolString(value, fallback) {
  if (typeof value !== 'string') return fallback;
  const trimmed = value.trim();
  if (!trimmed || UNSAFE_TOOL_CHARS_RE.test(trimmed)) return fallback;
  return trimmed;
}

// Opt-in external N3 executor (e.g. agy from a Claude harness). null = disabled.
// Needs cli + modelo + absolute ruta + vigenteHasta (YYYY-MM-DD) not yet past.
const ABS_PATH_RE = /^([A-Za-z]:[\/]|\/)/;

function sanitizeExecutorExterno(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const cli = sanitizeToolString(raw.cli, null);
  const modelo = sanitizeToolString(raw.modelo, null);
  const ruta = sanitizeToolString(raw.ruta, null);
  const hasta = typeof raw.vigenteHasta === 'string' ? raw.vigenteHasta.trim() : '';
  if (!cli || !modelo || !ruta || !ABS_PATH_RE.test(ruta)) return null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(hasta)) return null;
  if (hasta < new Date().toISOString().slice(0, 10)) return null;
  return { cli, modelo, ruta, vigenteHasta: hasta };
}

function getToolsConfig(repoRoot) {
  const defaults = {
    pythonBin: DEFAULT_TOOLS_CONFIG.pythonBin,
    boardTool: DEFAULT_TOOLS_CONFIG.boardTool,
    baseBranch: DEFAULT_TOOLS_CONFIG.baseBranch,
    protectedBranches: [...DEFAULT_TOOLS_CONFIG.protectedBranches],
    uiSdk: DEFAULT_TOOLS_CONFIG.uiSdk,
    executorExterno: DEFAULT_TOOLS_CONFIG.executorExterno,
    hooks: { ...DEFAULT_TOOLS_CONFIG.hooks },
    memory: { ...DEFAULT_TOOLS_CONFIG.memory },
  };

  let raw = null;
  try {
    raw = JSON.parse(fs.readFileSync(getToolsConfigPath(repoRoot), 'utf8').replace(/^\uFEFF/, ''));
  } catch (e) {
    return defaults;
  }

  if (!raw || typeof raw !== 'object') return defaults;
  const src = raw.tools && typeof raw.tools === 'object' ? { ...raw, ...raw.tools } : raw;

  const branches = Array.isArray(src.protectedBranches)
    ? src.protectedBranches.map((b) => sanitizeToolString(b, null)).filter(Boolean)
    : [];

  const hooks = src.hooks && typeof src.hooks === 'object' ? src.hooks : {};
  const memory = src.memory && typeof src.memory === 'object' ? src.memory : {};

  return {
    pythonBin: sanitizeToolString(src.pythonBin, defaults.pythonBin),
    boardTool: sanitizeToolString(src.boardTool, defaults.boardTool),
    baseBranch: sanitizeToolString(src.baseBranch, defaults.baseBranch),
    protectedBranches: branches.length > 0 ? branches : defaults.protectedBranches,
    uiSdk: typeof src.uiSdk === 'boolean' ? src.uiSdk : defaults.uiSdk,
    executorExterno: sanitizeExecutorExterno(src.executorExterno),
    hooks: {
      protectSpecs:
        typeof hooks.protectSpecs === 'boolean' ? hooks.protectSpecs : defaults.hooks.protectSpecs,
      postEditLint:
        typeof hooks.postEditLint === 'boolean' ? hooks.postEditLint : defaults.hooks.postEditLint,
      stopGate: VALID_STOP_GATES.includes(hooks.stopGate) ? hooks.stopGate : defaults.hooks.stopGate,
      promptGraphContext: hooks.promptGraphContext === true,
      promptGraphContextTimeoutMs:
        Number.isFinite(hooks.promptGraphContextTimeoutMs) &&
        Number.isInteger(hooks.promptGraphContextTimeoutMs) &&
        hooks.promptGraphContextTimeoutMs >= 50 &&
        hooks.promptGraphContextTimeoutMs <= 10000
          ? hooks.promptGraphContextTimeoutMs
          : defaults.hooks.promptGraphContextTimeoutMs,
    },
    memory: {
      scope: VALID_MEMORY_SCOPES.includes(memory.scope) ? memory.scope : defaults.memory.scope,
      graphScope:
        VALID_GRAPH_SCOPES.includes(memory.graphScope) ? memory.graphScope : defaults.memory.graphScope,
    },
  };
}

module.exports = {
  DEFAULT_MODE,
  VALID_MODES,
  normalizeMode,
  findRepoRoot,
  getModeDir,
  getModePath,
  getTrackPath,
  getTrack,
  hasPlan,
  isProjectSuiteRepo,
  repoRootForFile,
  mainCheckout,
  readStateFile,
  getMode,
  setMode,
  VALID_VISIBILITIES,
  VALID_TOPOLOGIES,
  MODEL_PRESETS,
  DEFAULT_SPECIALISTS,
  PARALLEL_SUFFIX,
  getOrchestrationPath,
  isOrcaEnvironment,
  resolveDefaultTopology,
  getModelPreset,
  getOrchestrationConfig,
  setOrchestrationConfig,
  DEFAULT_TOOLS_CONFIG,
  VALID_STOP_GATES,
  VALID_MEMORY_SCOPES,
  VALID_GRAPH_SCOPES,
  getToolsConfigPath,
  getToolsConfig,
};

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');

const {
  normalizeMode,
  findRepoRoot,
  isProjectSuiteRepo,
  getMode,
  setMode,
  getModePath,
  getTrack,
  getTrackPath,
  DEFAULT_MODE,
  VALID_MODES,
  DEFAULT_TOOLS_CONFIG,
  VALID_MEMORY_SCOPES,
  VALID_GRAPH_SCOPES,
  getToolsConfigPath,
  getToolsConfig,
} = require('../../hooks/project-suite-config');

function mkTempRepo() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'project-suite-test-'));
  fs.mkdirSync(path.join(dir, '.git'));
  return dir;
}

test('normalizeMode accepts only the 4 valid modes, case-insensitively', () => {
  assert.deepEqual(VALID_MODES, ['estricto', 'relajado', 'delegacion-total', 'off']);
  assert.equal(normalizeMode('ESTRICTO'), 'estricto');
  assert.equal(normalizeMode(' relajado '), 'relajado');
  assert.equal(normalizeMode('DELEGACION-TOTAL'), 'delegacion-total');
  assert.equal(normalizeMode(' delegacion-total\n'), 'delegacion-total');
  assert.equal(normalizeMode('off'), 'off');
  assert.equal(normalizeMode('bogus'), null);
  assert.equal(normalizeMode('delegacion_total'), null);
  assert.equal(normalizeMode(undefined), null);
});

test('findRepoRoot walks up to the nearest .git directory', () => {
  const saved = process.env.CLAUDE_PROJECT_DIR;
  delete process.env.CLAUDE_PROJECT_DIR;
  try {
    const repo = mkTempRepo();
    const nested = path.join(repo, 'a', 'b', 'c');
    fs.mkdirSync(nested, { recursive: true });
    assert.equal(findRepoRoot(nested), repo);
  } finally {
    if (saved !== undefined) process.env.CLAUDE_PROJECT_DIR = saved;
  }
});

test('findRepoRoot falls back to the start dir when no .git is found', () => {
  const saved = process.env.CLAUDE_PROJECT_DIR;
  delete process.env.CLAUDE_PROJECT_DIR;
  try {
    const orphan = fs.mkdtempSync(path.join(os.tmpdir(), 'project-suite-orphan-'));
    assert.equal(findRepoRoot(orphan), orphan);
  } finally {
    if (saved !== undefined) process.env.CLAUDE_PROJECT_DIR = saved;
  }
});

test('findRepoRoot prefers CLAUDE_PROJECT_DIR when set', () => {
  process.env.CLAUDE_PROJECT_DIR = '/some/fixed/path';
  try {
    assert.equal(findRepoRoot('/anywhere/else'), '/some/fixed/path');
  } finally {
    delete process.env.CLAUDE_PROJECT_DIR;
  }
});

test('isProjectSuiteRepo is false for a plain repo with no project-suite docs', () => {
  const repo = mkTempRepo();
  assert.equal(isProjectSuiteRepo(repo), false);
});

test('isProjectSuiteRepo is true when docs/plan/plan_maestro.md exists', () => {
  const repo = mkTempRepo();
  fs.mkdirSync(path.join(repo, 'docs', 'plan'), { recursive: true });
  fs.writeFileSync(path.join(repo, 'docs', 'plan', 'plan_maestro.md'), '# plan');
  assert.equal(isProjectSuiteRepo(repo), true);
});

test('isProjectSuiteRepo is true when .project-suite/ exists even without plan_maestro.md', () => {
  const repo = mkTempRepo();
  fs.mkdirSync(path.join(repo, '.project-suite'));
  assert.equal(isProjectSuiteRepo(repo), true);
});

test('getMode precedence: env var wins over the state file', () => {
  const repo = mkTempRepo();
  setMode('relajado', repo);
  process.env.PROJECT_SUITE_MODE = 'off';
  try {
    assert.equal(getMode(repo), 'off');
  } finally {
    delete process.env.PROJECT_SUITE_MODE;
  }
});

test('getMode falls back to the default when nothing is set', () => {
  const repo = mkTempRepo();
  assert.equal(getMode(repo), DEFAULT_MODE);
});

test('setMode writes the normalized value and getMode reads it back', () => {
  const repo = mkTempRepo();
  setMode('ESTRICTO', repo);
  assert.equal(fs.readFileSync(getModePath(repo), 'utf8'), 'estricto');
  assert.equal(getMode(repo), 'estricto');
});

test('setMode persists delegacion-total deterministically (normalized, file wins over default)', () => {
  const repo = mkTempRepo();
  assert.equal(setMode(' Delegacion-Total ', repo), 'delegacion-total');
  assert.equal(fs.readFileSync(getModePath(repo), 'utf8'), 'delegacion-total');
  delete process.env.PROJECT_SUITE_MODE;
  assert.equal(getMode(repo), 'delegacion-total');
});

test('setMode rejects an invalid mode and returns null without writing', () => {
  const repo = mkTempRepo();
  const result = setMode('bogus', repo);
  assert.equal(result, null);
  assert.equal(fs.existsSync(getModePath(repo)), false);
});

test('setMode returns null instead of throwing when a file blocks the .project-suite directory path', () => {
  const repo = mkTempRepo();
  fs.writeFileSync(path.join(repo, '.project-suite'), 'blocking file');
  let result;
  assert.doesNotThrow(() => {
    result = setMode('estricto', repo);
  });
  assert.equal(result, null);
});

test('getTrack returns null when no track file exists', () => {
  const dir = mkTempRepo();
  assert.equal(getTrack(dir), null);
});

test('getTrack reads and trims .project-suite/track', () => {
  const dir = mkTempRepo();
  fs.mkdirSync(path.dirname(getTrackPath(dir)), { recursive: true });
  fs.writeFileSync(getTrackPath(dir), 'cartilla_1065\n');
  assert.equal(getTrack(dir), 'cartilla_1065');
});

test('getTrack returns null for an empty track file', () => {
  const dir = mkTempRepo();
  fs.mkdirSync(path.dirname(getTrackPath(dir)), { recursive: true });
  fs.writeFileSync(getTrackPath(dir), '   \n');
  assert.equal(getTrack(dir), null);
});

test('getToolsConfig returns defaults when config.json does not exist or is invalid', () => {
  const repo = mkTempRepo();
  assert.deepEqual(getToolsConfig(repo), DEFAULT_TOOLS_CONFIG);

  fs.mkdirSync(path.dirname(getToolsConfigPath(repo)), { recursive: true });
  fs.writeFileSync(getToolsConfigPath(repo), '{invalid json');
  assert.deepEqual(getToolsConfig(repo), DEFAULT_TOOLS_CONFIG);
});

test('getToolsConfig reads .project-suite/config.json and sanitizes unsafe shell characters', () => {
  const repo = mkTempRepo();
  fs.mkdirSync(path.dirname(getToolsConfigPath(repo)), { recursive: true });
  fs.writeFileSync(
    getToolsConfigPath(repo),
    JSON.stringify({
      pythonBin: 'uv run python',
      boardTool: 'tools/board.py',
      baseBranch: 'develop; rm -rf /',
      protectedBranches: ['main', 'release && evil', 'integracion'],
    })
  );

  const cfg = getToolsConfig(repo);
  assert.equal(cfg.pythonBin, 'uv run python');
  assert.equal(cfg.boardTool, 'tools/board.py');
  assert.equal(cfg.baseBranch, DEFAULT_TOOLS_CONFIG.baseBranch);
  assert.deepEqual(cfg.protectedBranches, ['main', 'integracion']);
});

test('getToolsConfig: memory defaults y sanitizacion de scope/graphScope', () => {
  assert.deepEqual(VALID_MEMORY_SCOPES, ['local', 'global', 'both']);
  assert.deepEqual(VALID_GRAPH_SCOPES, ['local', 'global']);
  assert.deepEqual(DEFAULT_TOOLS_CONFIG.memory, { scope: 'local', graphScope: 'local' });
  const repo = mkTempRepo();
  assert.deepEqual(getToolsConfig(repo).memory, { scope: 'local', graphScope: 'local' });
  const write = (v) => {
    fs.mkdirSync(path.dirname(getToolsConfigPath(repo)), { recursive: true });
    fs.writeFileSync(getToolsConfigPath(repo), JSON.stringify({ memory: v }));
  };
  write({ scope: 'global', graphScope: 'global' });
  assert.deepEqual(getToolsConfig(repo).memory, { scope: 'global', graphScope: 'global' });
  write({ scope: 'both', graphScope: 'local' });
  assert.deepEqual(getToolsConfig(repo).memory, { scope: 'both', graphScope: 'local' });
  write({ scope: 'bogus', graphScope: 'both' });
  assert.deepEqual(getToolsConfig(repo).memory, { scope: 'local', graphScope: 'local' });
  write({ scope: 42, graphScope: null });
  assert.deepEqual(getToolsConfig(repo).memory, { scope: 'local', graphScope: 'local' });
  write('not-an-object');
  assert.deepEqual(getToolsConfig(repo).memory, { scope: 'local', graphScope: 'local' });
});

test('getToolsConfig: executorExterno es opt-in, exige ruta absoluta y vigencia', () => {
  const repo = mkTempRepo();
  const write = (v) => {
    fs.mkdirSync(path.dirname(getToolsConfigPath(repo)), { recursive: true });
    fs.writeFileSync(getToolsConfigPath(repo), JSON.stringify({ executorExterno: v }));
  };
  const ok = { cli: 'agy', modelo: 'gemini-4-hydrogen-medium', ruta: 'C:/bin/agy.exe', vigenteHasta: '2999-01-01' };
  assert.equal(getToolsConfig(repo).executorExterno, null);
  write(ok);
  assert.deepEqual(getToolsConfig(repo).executorExterno, ok);
  write({ ...ok, ruta: 'agy' });
  assert.equal(getToolsConfig(repo).executorExterno, null);
  write({ ...ok, vigenteHasta: '2000-01-01' });
  assert.equal(getToolsConfig(repo).executorExterno, null);
});

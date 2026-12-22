const test = require('node:test');
const assert = require('node:assert/strict');
const {
  getInstructions,
  ESTRICTO_TEXT,
  RELAJADO_TEXT,
  DELEGACION_TOTAL_TEXT,
} = require('../../hooks/project-suite-instructions');

const STATE_SEPARATOR = '\n---\nEstado de sesión: ';

test('getInstructions returns the estricto text by default', () => {
  assert.equal(getInstructions(undefined), ESTRICTO_TEXT);
});

test('getInstructions returns the estricto text for "estricto"', () => {
  assert.equal(getInstructions('estricto'), ESTRICTO_TEXT);
});

test('getInstructions returns the relajado text for "relajado"', () => {
  assert.equal(getInstructions('relajado'), RELAJADO_TEXT);
});

test('getInstructions returns the delegacion-total text for "delegacion-total"', () => {
  assert.equal(getInstructions('delegacion-total'), DELEGACION_TOTAL_TEXT);
  assert.equal(getInstructions(' DELEGACION-TOTAL '), DELEGACION_TOTAL_TEXT);
});

test('getInstructions returns an empty string for "off"', () => {
  assert.equal(getInstructions('off'), '');
});

test('getInstructions falls back to estricto for an invalid mode', () => {
  assert.equal(getInstructions('bogus'), ESTRICTO_TEXT);
});

test('ESTRICTO_TEXT uses blocking language and mentions the 3 gates', () => {
  assert.match(ESTRICTO_TEXT, /nueva-fase/);
  assert.match(ESTRICTO_TEXT, /verificar-dod/);
  assert.match(ESTRICTO_TEXT, /auditar-coherencia/);
});

test('RELAJADO_TEXT uses suggestion language ("considera")', () => {
  assert.match(RELAJADO_TEXT, /considera/);
});

test('ESTRICTO_TEXT and RELAJADO_TEXT are distinguishable by content (catches an accidental swap)', () => {
  assert.notEqual(ESTRICTO_TEXT, RELAJADO_TEXT);
  // "auditar-coherencia" only appears in the blocking (estricto) text.
  assert.doesNotMatch(RELAJADO_TEXT, /auditar-coherencia/);
  // "considera" (soft-suggestion language) only appears in the relajado text.
  assert.doesNotMatch(ESTRICTO_TEXT, /\bconsidera\b/);
});

test('DELEGACION_TOTAL_TEXT prunes direct editing and delegates 100% of mutations', () => {
  assert.match(DELEGACION_TOTAL_TEXT, /NO edita código, tests ni docs/);
  assert.match(DELEGACION_TOTAL_TEXT, /100%/);
  assert.match(DELEGACION_TOTAL_TEXT, /subagentes/);
  // The one exception: a small, already clear change.
  assert.match(DELEGACION_TOTAL_TEXT, /salvo\nun cambio pequeño y ya claro de 1 o 2 archivos/);
  // Orchestrator keeps research, architecture, active verification, cold audit, commits.
  for (const kept of ['investigación', 'arquitectura', 'Verificación Activa', 'Auditoría', 'commits']) {
    assert.ok(DELEGACION_TOTAL_TEXT.includes(kept), `debe reservar "${kept}" al Orquestador`);
  }
  // No direct-edit directive survives the pruning.
  assert.doesNotMatch(DELEGACION_TOTAL_TEXT, /escribe(?:r)? código/);
  assert.doesNotMatch(DELEGACION_TOTAL_TEXT, /^MODO (ESTRICTO|RELAJADO)/);
});

test('DELEGACION_TOTAL_TEXT is distinguishable from the other modes', () => {
  assert.notEqual(DELEGACION_TOTAL_TEXT, ESTRICTO_TEXT);
  assert.notEqual(DELEGACION_TOTAL_TEXT, RELAJADO_TEXT);
});

test('the estricto text names the active track in the trailing state block', () => {
  const text = getInstructions('estricto', 'cartilla_1065');
  assert.match(text, /cartilla_1065/);
  assert.ok(text.startsWith(ESTRICTO_TEXT));
});

test('the estricto text omits the state block when there is no track', () => {
  const text = getInstructions('estricto', null);
  assert.equal(text, ESTRICTO_TEXT);
  assert.ok(!text.includes('Estado de sesión'));
});

test('off returns an empty string regardless of the track and tools', () => {
  assert.equal(getInstructions('off', 'cartilla_1065'), '');
  assert.equal(getInstructions('off', 'cartilla_1065', { pythonBin: 'py -3' }), '');
});

test('default toolsConfig adds no state block to any mode', () => {
  const defaults = { pythonBin: 'python', boardTool: 'scripts/tablero.py' };
  assert.equal(getInstructions('estricto', null, defaults), ESTRICTO_TEXT);
  assert.equal(getInstructions('relajado', null, defaults), RELAJADO_TEXT);
  assert.equal(getInstructions('delegacion-total', null, defaults), DELEGACION_TOTAL_TEXT);
});

test('non-default pythonBin and boardTool are reported in the trailing state block', () => {
  const custom = getInstructions('estricto', null, {
    pythonBin: 'py -3',
    boardTool: 'tools/custom_board.py',
  });
  assert.ok(custom.startsWith(ESTRICTO_TEXT));
  assert.ok(custom.includes(STATE_SEPARATOR));
  assert.match(custom, /pythonBin=py -3/);
  assert.match(custom, /boardTool=tools\/custom_board\.py/);
  // The static prefix is never rewritten by the tool paths.
  assert.ok(custom.slice(0, ESTRICTO_TEXT.length) === ESTRICTO_TEXT);
  assert.match(custom, /python scripts\/tablero\.py --rutas/);
});

test('the static prefix is byte-identical across track and toolsConfig variations', () => {
  const variants = [
    getInstructions('estricto'),
    getInstructions('estricto', 'cartilla_1065'),
    getInstructions('estricto', null, { pythonBin: 'py -3' }),
    getInstructions('estricto', 'otro_track', {
      pythonBin: 'uv run python',
      boardTool: 'tools/board.py',
    }),
    getInstructions('ESTRICTO', 'track con espacios', { pythonBin: 'python3' }),
  ];
  for (const text of variants) {
    assert.equal(text.slice(0, ESTRICTO_TEXT.length), ESTRICTO_TEXT);
  }

  const relajado = getInstructions('relajado', 'cartilla_1065', { pythonBin: 'py -3' });
  assert.equal(relajado.slice(0, RELAJADO_TEXT.length), RELAJADO_TEXT);

  const total = getInstructions('delegacion-total', 'cartilla_1065', { boardTool: 'tools/b.py' });
  assert.equal(total.slice(0, DELEGACION_TOTAL_TEXT.length), DELEGACION_TOTAL_TEXT);
});

test('the state block appears only once and always at the end', () => {
  const text = getInstructions('estricto', 'cartilla_1065', {
    pythonBin: 'py -3',
    boardTool: 'tools/board.py',
  });
  const index = text.indexOf(STATE_SEPARATOR);
  assert.ok(index > 0);
  assert.equal(text.indexOf(STATE_SEPARATOR, index + 1), -1);
  assert.equal(text.lastIndexOf('Estado de sesión'), index + '\n---\n'.length);
  // Nothing dynamic precedes the separator.
  assert.equal(text.slice(0, index), ESTRICTO_TEXT);
});

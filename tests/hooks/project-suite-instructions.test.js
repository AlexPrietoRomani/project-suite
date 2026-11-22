const test = require('node:test');
const assert = require('node:assert/strict');
const { getInstructions, ESTRICTO_TEXT, RELAJADO_TEXT } = require('../../hooks/project-suite-instructions');

test('getInstructions returns the estricto text by default', () => {
  assert.equal(getInstructions(undefined), ESTRICTO_TEXT);
});

test('getInstructions returns the estricto text for "estricto"', () => {
  assert.equal(getInstructions('estricto'), ESTRICTO_TEXT);
});

test('getInstructions returns the relajado text for "relajado"', () => {
  assert.equal(getInstructions('relajado'), RELAJADO_TEXT);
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

test('the estricto text names the active track when there is one', () => {
  const text = getInstructions('estricto', 'cartilla_1065');
  assert.match(text, /cartilla_1065/);
});

test('the estricto text omits the track line when there is none', () => {
  assert.doesNotMatch(getInstructions('estricto', null), /Track activo/);
});

test('off returns an empty string regardless of the track', () => {
  assert.equal(getInstructions('off', 'cartilla_1065'), '');
});

test('getInstructions interpolates pythonBin and boardTool from toolsConfig without breaking defaults', () => {
  assert.equal(
    getInstructions('estricto', null, { pythonBin: 'python', boardTool: 'scripts/tablero.py' }),
    ESTRICTO_TEXT
  );
  const custom = getInstructions('estricto', null, {
    pythonBin: 'py -3',
    boardTool: 'tools/custom_board.py',
  });
  assert.match(custom, /py -3 tools\/custom_board\.py --rutas/);
  assert.match(custom, /`tools\/custom_board\.py --indice`/);
});

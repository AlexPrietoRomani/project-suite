const test = require('node:test');
const assert = require('node:assert/strict');
const { DELEGACION_TOTAL_TEXT, buildStateBlock } = require('../../hooks/project-suite-instructions');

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
});

test('the state block names only what differs from the defaults', () => {
  assert.equal(buildStateBlock(null), '');
  assert.equal(buildStateBlock(null, { pythonBin: 'python', boardTool: 'scripts/tablero.py' }), '');
  const text = buildStateBlock('cartilla_1065', { pythonBin: 'py -3', boardTool: 'tools/custom_board.py' });
  assert.ok(text.startsWith('\n---\nEstado de sesión: '));
  for (const part of ['track=cartilla_1065', 'pythonBin=py -3', 'boardTool=tools/custom_board.py']) {
    assert.ok(text.includes(part), part);
  }
});

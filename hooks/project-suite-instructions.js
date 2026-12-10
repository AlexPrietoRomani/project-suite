#!/usr/bin/env node
// project-suite — ruleset text per mode. Pure function, no I/O.
// Each mode is ONE static string injected every turn: byte-identical or the
// provider prompt cache misses. Session values go in the trailing state block.

const { normalizeMode, DEFAULT_MODE } = require('./project-suite-config');

const ESTRICTO_TEXT =
  'MODO ESTRICTO (project-suite) — antes de escribir código para cualquier cambio nuevo, corre\n' +
  '/project-suite:nueva-fase. No marques una Tarea como [X] en el tablero del track activo\n' +
  '(`python scripts/tablero.py --rutas`) sin verificar-dod en verde. Al cerrar cada Sub fase,\n' +
  'corre `tablero.py --indice` (y `--sync` si estás en una worktree de `/fase`). Todo commit va\n' +
  'por semantic-commit; toda PR por pull-request. Si el cambio toca architecture.md o\n' +
  'diseno_db.md, corre auditar-coherencia ANTES de commitear. Ante cualquier bloqueo, consulta\n' +
  'docs/logs/log.md primero.';

const RELAJADO_TEXT =
  'MODO RELAJADO (project-suite) — para cambios grandes, considera /project-suite:nueva-fase.\n' +
  'Cuando cierres una Tarea, recuerda correr verificar-dod cuando puedas. Sigue usando\n' +
  'semantic-commit y pull-request para el historial. Revisa la coherencia de architecture.md/\n' +
  'diseno_db.md periódicamente — no hace falta en cada commit.';

const DELEGACION_TOTAL_TEXT =
  'MODO DELEGACIÓN TOTAL (project-suite) — el Orquestador NO edita código, tests ni docs:\n' +
  'delega el 100% de esas mutaciones a subagentes (Especialista o Ejecutor). Conserva solo\n' +
  'investigación, arquitectura, Verificación Activa, Auditoría en Frío y los commits\n' +
  '(semantic-commit) y PRs (pull-request). No marques una Tarea como [X] sin verificar-dod en\n' +
  'verde; al cerrar una Sub fase corre `tablero.py --indice`. Si toca architecture.md o\n' +
  'diseno_db.md, delega auditar-coherencia antes del commit. Ante cualquier bloqueo, consulta\n' +
  'docs/logs/log.md primero. El N2 tampoco redacta código: delega en N3, revisa y commitea.';

const STATIC_TEXT = {
  estricto: ESTRICTO_TEXT,
  relajado: RELAJADO_TEXT,
  'delegacion-total': DELEGACION_TOTAL_TEXT,
};

function buildStateBlock(track, toolsConfig) {
  const py = ((toolsConfig && toolsConfig.pythonBin) || '').trim() || 'python';
  const bt = ((toolsConfig && toolsConfig.boardTool) || '').trim() || 'scripts/tablero.py';
  const parts = [];
  if (track) parts.push('track=' + track);
  if (py !== 'python') parts.push('pythonBin=' + py);
  if (bt !== 'scripts/tablero.py') parts.push('boardTool=' + bt);
  if (!parts.length) return '';
  return '\n---\nEstado de sesión: ' + parts.join('; ') +
    '. Úsalos en los comandos anteriores.';
}

function getInstructions(mode, track, toolsConfig) {
  const effective = normalizeMode(mode) || DEFAULT_MODE;
  const base = STATIC_TEXT[effective];
  if (!base) return ''; // 'off'
  return base + buildStateBlock(track, toolsConfig);
}

module.exports = { ESTRICTO_TEXT, RELAJADO_TEXT, DELEGACION_TOTAL_TEXT, getInstructions };

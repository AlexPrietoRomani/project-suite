#!/usr/bin/env node
// project-suite — ruleset text per mode. Pure function, no I/O.
// Each mode is ONE static string injected every turn: byte-identical or the
// provider prompt cache misses. Session values go in the trailing state block.

const { normalizeMode, DEFAULT_MODE } = require('./project-suite-config');

const ESTRICTO_TEXT =
  'MODO ESTRICTO (project-suite) — cambio nuevo: /project-suite:nueva-fase antes de codificar.\n' +
  '[X] solo con verificar-dod en verde (`python scripts/tablero.py --rutas`). Al cerrar Sub fase:\n' +
  'tablero.py --indice (--sync en worktree /fase). semantic-commit / pull-request. Si tocas\n' +
  'architecture.md o diseno_db.md: auditar-coherencia antes del commit. Bloqueo: skill bitacora.\n' +
  '(Los hooks refuerzan estos gates; aquí solo va el orden.)';

const RELAJADO_TEXT =
  'MODO RELAJADO (project-suite) — en cambios grandes considera /project-suite:nueva-fase; al\n' +
  'cerrar Tareas corre verificar-dod cuando puedas. Usa semantic-commit y pull-request.\n' +
  'Revisa architecture.md/diseno_db.md periódicamente, no en cada commit.';

const DELEGACION_TOTAL_TEXT =
  'MODO DELEGACIÓN TOTAL (project-suite) — el Orquestador NO edita código, tests ni docs, salvo\n' +
  'un cambio pequeño y ya claro de 1 o 2 archivos (con su test si hay lógica): ese lo hace él.\n' +
  'El resto, 100% de mutaciones a subagentes. Conserva investigación, arquitectura,\n' +
  'Verificación Activa, Auditoría en Frío, commits (semantic-commit) y PRs (pull-request).\n' +
  '[X] solo con verificar-dod en verde; al cerrar Sub fase, tablero.py --indice. Si toca\n' +
  'architecture.md/diseno_db.md, delega auditar-coherencia antes del commit. Bloqueo:\n' +
  'skill bitacora. N2 tampoco redacta: delega en N3, revisa y commitea.';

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

module.exports = { ESTRICTO_TEXT, RELAJADO_TEXT, DELEGACION_TOTAL_TEXT, getInstructions, buildStateBlock };

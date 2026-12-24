#!/usr/bin/env node
// project-suite — Claude Code SubagentStart hook: hands every subagent the repo
// rules (.project-suite/reglas.md) and how to run slow commands, so nobody repeats them in each brief.

const { findRepoRoot } = require('./project-suite-config');
const { readStdinJson } = require('./project-suite-guardrails');
const { buildSubagentText, usesProjectSuite, modeIsOff } = require('./project-suite-runtime');

// Claude Code already reminds the main Opus chat of this, almost never a subagent. Wording is as measured.
const SLOW_COMMANDS_TEXT =
  'Comandos lentos: PÁRTELOS en trozos independientes (por ejemplo, un archivo de tests cada uno) y ' +
  'córrelos a la vez en una sola llamada. Corre igual todas las pruebas y comprobaciones, también las lentas. ' +
  'No ahorres tiempo sobrecargando el equipo ni con resultados menos fiables.';

const payload = readStdinJson();
const repoRoot = findRepoRoot(payload.cwd || undefined);
if (usesProjectSuite(repoRoot) && !modeIsOff(repoRoot)) {
  const additionalContext = [buildSubagentText(repoRoot), SLOW_COMMANDS_TEXT].filter(Boolean).join('\n---\n');
  process.stdout.write(JSON.stringify({
    hookSpecificOutput: { hookEventName: 'SubagentStart', additionalContext },
  }));
}

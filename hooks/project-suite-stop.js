#!/usr/bin/env node
// project-suite — Claude Code Stop hook.
// Warns the user (systemMessage) or blocks the stop when the board or architecture drifted.

const { findRepoRoot, getToolsConfig } = require('./project-suite-config');
const { readStdinJson, evaluateStopGate } = require('./project-suite-guardrails');

const payload = readStdinJson();
const repoRoot = findRepoRoot(payload.cwd || undefined);
const result = evaluateStopGate(
  repoRoot,
  getToolsConfig(repoRoot),
  payload.stop_hook_active === true
);

if (result.action === 'block') {
  process.stdout.write(JSON.stringify({ decision: 'block', reason: result.reason }));
} else if (result.action === 'warn') {
  // stderr with exit 0 only reaches the debug log.
  process.stdout.write(JSON.stringify({ systemMessage: `project-suite: ${result.reason}` }));
}

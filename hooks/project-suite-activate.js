#!/usr/bin/env node
// project-suite — Claude Code SessionStart activation hook.
//
// Runs on startup/resume/clear/compact:
//   1. No-op if this repo never opted into project-suite.
//   2. Otherwise, self-heal a missing/deleted .project-suite/mode (default estricto).
//   3. Emit the mode reminder, the repo rules and the open items (empty for 'off').
//   4. In Claude Code only, add FOLLOW_THROUGH_TEXT: it was measured on Claude models.

const { findRepoRoot } = require('./project-suite-config');
const { FOLLOW_THROUGH_TEXT } = require('./project-suite-instructions');
const { ensureModeFile, buildSessionText, writeHookOutput } = require('./project-suite-runtime');

const repoRoot = findRepoRoot();
ensureModeFile(repoRoot);
const text = buildSessionText(repoRoot);
// Claude Code sets CLAUDE_PROJECT_DIR for its hooks.
writeHookOutput(text && process.env.CLAUDE_PROJECT_DIR ? `${text}\n---\n${FOLLOW_THROUGH_TEXT}` : text);

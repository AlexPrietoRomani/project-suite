#!/usr/bin/env node
// project-suite — Claude Code SessionStart activation hook.
//
// Runs on startup/resume/clear/compact:
//   1. No-op if this repo never opted into project-suite.
//   2. Otherwise, self-heal a missing/deleted .project-suite/mode (default estricto).
//   3. Emit the mode reminder, the repo rules and the open items (empty for 'off').

const { findRepoRoot } = require('./project-suite-config');
const { ensureModeFile, buildSessionText, writeHookOutput } = require('./project-suite-runtime');

const repoRoot = findRepoRoot();
ensureModeFile(repoRoot);
writeHookOutput(buildSessionText(repoRoot));

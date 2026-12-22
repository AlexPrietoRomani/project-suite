#!/usr/bin/env node
// project-suite — Claude Code SubagentStart hook: hands every subagent the repo
// rules (.project-suite/reglas.md), so nobody repeats them in each brief.

const { findRepoRoot } = require('./project-suite-config');
const { readStdinJson } = require('./project-suite-guardrails');
const { buildSubagentText } = require('./project-suite-runtime');

const payload = readStdinJson();
const additionalContext = buildSubagentText(findRepoRoot(payload.cwd || undefined));
if (additionalContext) {
  process.stdout.write(JSON.stringify({
    hookSpecificOutput: { hookEventName: 'SubagentStart', additionalContext },
  }));
}

#!/usr/bin/env node
// project-suite — Claude Code PostToolUse hook.
// Runs the fast linter on the file just edited and reports failures as context.

const { findRepoRoot, getToolsConfig, repoRootForFile } = require('./project-suite-config');
const { readStdinJson, runPostEditLint } = require('./project-suite-guardrails');

const payload = readStdinJson();
const input = payload.tool_input || {};
const filePath = input.file_path || input.path;
const repoRoot = repoRootForFile(filePath, findRepoRoot(payload.cwd || undefined), payload.cwd);
const result = runPostEditLint(repoRoot, filePath, getToolsConfig(repoRoot));

if (!result.ok) {
  process.stdout.write(JSON.stringify({
    hookSpecificOutput: {
      hookEventName: 'PostToolUse',
      additionalContext: `${result.tool} fallo tras editar: ${result.output}`,
    },
  }));
}

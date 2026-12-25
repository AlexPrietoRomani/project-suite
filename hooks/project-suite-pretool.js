#!/usr/bin/env node
// project-suite — Claude Code PreToolUse hook.
// Denies writes to the protected specs once planning exists, and backs up the plan
// and board files (usually outside git) before they are edited.

const { findRepoRoot, getToolsConfig, repoRootForFile } = require('./project-suite-config');
const { readStdinJson, checkSpecWriteGuard, backupPlanFile } = require('./project-suite-guardrails');

const payload = readStdinJson();
const input = payload.tool_input || {};
const filePath = input.file_path || input.path;
const repoRoot = repoRootForFile(filePath, findRepoRoot(payload.cwd || undefined), payload.cwd);
const result = checkSpecWriteGuard(repoRoot, filePath, getToolsConfig(repoRoot));

if (!result.allowed) {
  process.stdout.write(JSON.stringify({
    hookSpecificOutput: {
      hookEventName: 'PreToolUse',
      permissionDecision: 'deny',
      permissionDecisionReason: result.reason,
    },
  }));
} else {
  backupPlanFile(repoRoot, filePath);
}

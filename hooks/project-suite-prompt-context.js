#!/usr/bin/env node
// project-suite — UserPromptSubmit hook (opt-in): injects a brief code-graph
// context block for identifiers mentioned in the user's prompt.
// Never blocks the prompt: always exits 0, failures go to stderr only.

const { findRepoRoot, getToolsConfig } = require('./project-suite-config');
const { buildPromptGraphContext } = require('./project-suite-guardrails');

function main(input) {
  try {
    let data = {};
    try {
      data = input && input.trim() ? JSON.parse(input.replace(/^﻿/, '')) : {};
    } catch (e) {
      data = {};
    }
    const rawPrompt = data.prompt || data.user_prompt || data.message || '';
    const promptText = typeof rawPrompt === 'string'
      ? rawPrompt
      : (rawPrompt && typeof rawPrompt.text === 'string' ? rawPrompt.text : '');
    const repoRoot = findRepoRoot();
    const config = getToolsConfig(repoRoot);
    const result = buildPromptGraphContext(repoRoot, promptText, config);
    if (result && result.context) {
      process.stdout.write(result.context);
    }
  } catch (e) {
    try {
      process.stderr.write(`project-suite: buildPromptGraphContext fallo: ${String((e && e.message) || e)}\n`);
    } catch (_) {
      // never block the prompt
    }
  } finally {
    process.exit(0);
  }
}

if (require.main === module) {
  let input = '';
  process.stdin.on('data', (chunk) => { input += chunk; });
  process.stdin.on('end', () => main(input));
}

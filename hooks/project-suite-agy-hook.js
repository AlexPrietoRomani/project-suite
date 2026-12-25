#!/usr/bin/env node
// project-suite — Antigravity lifecycle hook.
// One entrypoint for SessionStart, PreInvocation, PreToolUse, PostToolUse and Stop: the event
// comes in payload.hookEventName and the reply is a single JSON object.

const fs = require('fs');
const path = require('path');
const {
  findRepoRoot,
  getToolsConfig,
  isProjectSuiteRepo,
  repoRootForFile,
  setMode,
  normalizeMode,
} = require('./project-suite-config');
const { ensureModeFile, buildSessionText, buildSubagentText } = require('./project-suite-runtime');
const {
  readStdinJson,
  checkSpecWriteGuard,
  backupPlanFile,
  runPostEditLint,
  evaluateStopGate,
  buildPromptGraphContext,
} = require('./project-suite-guardrails');

const payload = readStdinJson();
const workspacePaths = Array.isArray(payload.workspacePaths) ? payload.workspacePaths : [];
const toolArgs = (payload.toolCall && payload.toolCall.args) || payload.tool_input || {};
const filePath =
  toolArgs.AbsolutePath || toolArgs.TargetFile || toolArgs.Path || toolArgs.file_path || toolArgs.path;

// agy may run inside a Claude Code session; that variable names Claude's project, not this one.
delete process.env.CLAUDE_PROJECT_DIR;
const cwd = payload.cwd || workspacePaths[0] || undefined;
const repoRoot = repoRootForFile(filePath, findRepoRoot(cwd), cwd);
const config = getToolsConfig(repoRoot);

// agy's Stop has no channel for a warning, so it is delivered at the start of the next turn.
const pendingWarning = path.join(repoRoot, '.project-suite', 'aviso-pendiente');

function takePendingWarning() {
  try {
    const text = fs.readFileSync(pendingWarning, 'utf8');
    fs.unlinkSync(pendingWarning);
    return text;
  } catch (e) {
    return '';
  }
}

function reply(value) {
  process.stdout.write(JSON.stringify(value));
}

if (payload.hookEventName === 'SessionStart') {
  ensureModeFile(repoRoot);
  const text = buildSessionText(repoRoot);
  reply(text ? { injectSteps: [{ systemMessage: { systemMessage: text } }] } : {});
} else if (payload.hookEventName === 'PreInvocation') {
  if (typeof payload.invocationNum === 'number' && payload.invocationNum > 0) {
    reply({});
  } else {
    const promptText = typeof payload.lastUserInput === 'string' ? payload.lastUserInput : '';
    // Mode tracking: same variants as project-suite-mode-tracker.js, plus bare /modo.
    const match = promptText.trim().toLowerCase().match(/^[/@$](?:project-suite:)?modo\b\s*(\S*)/);
    if (match && match[1] && isProjectSuiteRepo(repoRoot)) {
      const mode = normalizeMode(match[1]);
      if (mode) setMode(mode, repoRoot);
    }
    let result = null;
    try {
      result = buildPromptGraphContext(repoRoot, promptText, config);
    } catch (e) {
      result = null;
    }
    const texts = [takePendingWarning(), result && result.context].filter(Boolean);
    reply(texts.length ? { injectSteps: texts.map((text) => ({ systemMessage: { systemMessage: text } })) } : {});
  }
} else if (payload.hookEventName === 'PreToolUse') {
  const toolName = (payload.toolCall && payload.toolCall.name) || payload.tool_name || '';
  if (toolName === 'invoke_subagent') {
    if (typeof toolArgs.Prompt === 'string') {
      const subagentText = buildSubagentText(repoRoot);
      if (subagentText && !toolArgs.Prompt.includes(subagentText)) {
        reply({ decision: 'allow', overwrite: { Prompt: `${toolArgs.Prompt}\n\n---\n${subagentText}` } });
      } else {
        reply({ decision: 'allow' });
      }
    } else {
      reply({ decision: 'allow' });
    }
  } else {
    const result = checkSpecWriteGuard(repoRoot, filePath, config);
    if (result.allowed) backupPlanFile(repoRoot, filePath);
    reply(result.allowed ? { decision: 'allow' } : { decision: 'deny', reason: result.reason });
  }
} else if (payload.hookEventName === 'PostToolUse') {
  const result = runPostEditLint(repoRoot, filePath, config);
  // overwriteResult must be a string and replaces the tool's own result, so it says the edit was saved.
  reply(result.ok || payload.error ? {} : {
    overwriteResult: `${filePath} se guardo. ${result.tool} fallo tras editar:\n${result.output}`,
  });
} else if (payload.hookEventName === 'Stop') {
  const result = evaluateStopGate(repoRoot, config, payload.continuationActive === true);
  takePendingWarning(); // an older warning no longer describes the repo
  if (result.action === 'warn') {
    try {
      fs.mkdirSync(path.dirname(pendingWarning), { recursive: true });
      fs.writeFileSync(pendingWarning, `project-suite: ${result.reason}`);
    } catch (e) {
      process.stderr.write(`${result.reason}\n`);
    }
  }
  reply(result.action === 'block' ? { decision: 'continue', reason: result.reason } : {});
} else {
  reply({});
}

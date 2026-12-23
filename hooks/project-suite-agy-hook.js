#!/usr/bin/env node
// project-suite — Antigravity lifecycle hook.
// One entrypoint for SessionStart, PreInvocation, PreToolUse, PostToolUse and Stop: the event
// comes in payload.hookEventName and the reply is a single JSON object.

const {
  findRepoRoot,
  getToolsConfig,
  isProjectSuiteRepo,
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
const repoRoot = payload.cwd || workspacePaths[0] || findRepoRoot();
const config = getToolsConfig(repoRoot);

const toolArgs = (payload.toolCall && payload.toolCall.args) || payload.tool_input || {};
const filePath =
  toolArgs.AbsolutePath || toolArgs.TargetFile || toolArgs.Path || toolArgs.file_path || toolArgs.path;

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
    if (result && result.context) {
      reply({ injectSteps: [{ systemMessage: { systemMessage: result.context } }] });
    } else {
      reply({});
    }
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
  reply(result.ok ? {} : { overwriteResult: result });
} else if (payload.hookEventName === 'Stop') {
  const result = evaluateStopGate(repoRoot, config, payload.continuationActive === true);
  reply(result.action === 'block' ? { decision: 'continue', reason: result.reason } : {});
} else {
  reply({});
}

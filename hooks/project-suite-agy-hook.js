#!/usr/bin/env node
// project-suite — Antigravity lifecycle hook.
// One entrypoint for SessionStart, PreToolUse, PostToolUse and Stop: the event
// comes in payload.hookEventName and the reply is a single JSON object.

const {
  findRepoRoot,
  isProjectSuiteRepo,
  getMode,
  getTrack,
  getToolsConfig,
} = require('./project-suite-config');
const { ensureModeFile } = require('./project-suite-runtime');
const { getInstructions } = require('./project-suite-instructions');
const {
  readStdinJson,
  checkSpecWriteGuard,
  runPostEditLint,
  evaluateStopGate,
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
  if (!isProjectSuiteRepo(repoRoot)) {
    reply({});
  } else {
    ensureModeFile(repoRoot);
    const text = getInstructions(getMode(repoRoot), getTrack(repoRoot), config);
    reply(text ? { injectSteps: [{ systemMessage: { systemMessage: text } }] } : {});
  }
} else if (payload.hookEventName === 'PreToolUse') {
  const result = checkSpecWriteGuard(repoRoot, filePath, config);
  reply(result.allowed ? { decision: 'allow' } : { decision: 'deny', reason: result.reason });
} else if (payload.hookEventName === 'PostToolUse') {
  const result = runPostEditLint(repoRoot, filePath, config);
  reply(result.ok ? {} : { overwriteResult: result });
} else if (payload.hookEventName === 'Stop') {
  const result = evaluateStopGate(repoRoot, config, payload.continuationActive === true);
  reply(result.action === 'block' ? { decision: 'continue', reason: result.reason } : {});
} else {
  reply({});
}

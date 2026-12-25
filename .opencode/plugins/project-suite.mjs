// .opencode/plugins/project-suite.mjs
// project-suite — OpenCode plugin.
//
// Registers commands, skills, and injects the active mode's ruleset into
// every chat's system prompt. Mirrors the Claude Code SessionStart hook
// and reuses the shared CommonJS hook modules so both agents read one
// source of truth.
//
// OpenCode loads this as a server plugin — registered automatically in
// opencode.json's "plugin" array by scripts/sync_opencode.py once this file
// exists (see gen_opencode_json() in that script).
//
// This file is hand-authored and checked in — it is NOT generated/overwritten
// by scripts/sync_opencode.py, the same way ponytail keeps its own
// .opencode/plugins/ponytail.mjs as a static source file.
//
// One default export serves both plugin APIs: V2 reads `id` + `setup(ctx)`,
// V1 calls `server()`.

import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// findRepoRoot walks the filesystem up to the nearest .git. The transforms
// below run on every turn and the process cwd does not change between
// turns, so cache the result keyed by cwd (and refresh if cwd ever moves).
let repoRootCache = null;
function findRepoRootCached() {
  const cwd = process.cwd();
  if (!repoRootCache || repoRootCache.cwd !== cwd) {
    repoRootCache = { cwd, root: findRepoRoot() };
  }
  return repoRootCache.root;
}

// The shared hook modules and the frontmatter parser are CommonJS; bridge
// to them from this ES module.
const require = createRequire(import.meta.url);
const {
  findRepoRoot,
  isProjectSuiteRepo,
  repoRootForFile,
  setMode,
  normalizeMode,
  getToolsConfig,
} = require('../../hooks/project-suite-config');
const { ensureModeFile, buildSessionText, buildSubagentText } = require('../../hooks/project-suite-runtime');
const {
  checkSpecWriteGuard,
  backupPlanFile,
  runPostEditLint,
  evaluateStopGate,
  buildPromptGraphContext,
} = require('../../hooks/project-suite-guardrails');
const { parseCommandFile, parseSkillFile } = require('./project-suite-frontmatter.cjs');

const skillsDir = path.resolve(__dirname, '../../skills');

// V2 has no `config` hook: the domains that own these definitions own them
// now, so the command and skill files are read once here and handed to the
// transforms that register them.
function readCommands() {
  const dir = path.join(__dirname, '..', 'command');
  try {
    return fs.readdirSync(dir)
      .filter((file) => file.endsWith('.md'))
      .map((file) => {
        const parsed = parseCommandFile(path.join(dir, file));
        return parsed && { name: path.basename(file, '.md'), ...parsed };
      })
      .filter(Boolean);
  } catch (e) {
    return [];
  }
}

function readSkills() {
  try {
    return fs.readdirSync(skillsDir, { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .map((entry) => {
        const file = path.join(skillsDir, entry.name, 'SKILL.md');
        const parsed = parseSkillFile(file);
        return parsed && {
          id: entry.name,
          name: parsed.name || entry.name,
          description: parsed.description,
          path: file,
          content: parsed.body,
        };
      })
      .filter(Boolean);
  } catch (e) {
    return [];
  }
}

// Templates without $ARGUMENTS would drop what the user typed after the
// command (/project-suite:modo estricto), so append it instead.
function withArguments(template, input) {
  const text = String(input == null ? '' : input);
  if (template.includes('$ARGUMENTS')) return template.replaceAll('$ARGUMENTS', text);
  return text.trim() ? template + '\n\n' + text.trim() : template;
}

// Persist `/modo <nivel>` only inside a project-suite repo; an unrecognized
// level leaves the stored mode alone.
function persistMode(text) {
  const repoRoot = findRepoRootCached();
  if (!isProjectSuiteRepo(repoRoot)) return;
  const mode = normalizeMode(text);
  if (mode) setMode(mode, repoRoot);
}

// OpenCode tool input is not uniform across versions: file tools carry
// filePath in V1 and file_path/path in V2.
function editedFilePath(input) {
  if (!input || typeof input !== 'object') return null;
  return input.file_path || input.path || input.filePath || null;
}

// Only file-writing tools may touch a protected spec; a read of the same path
// must never be blocked. Covers OpenCode's edit/write/patch family.
const WRITE_TOOL_RE = /^(edit|write|patch|apply|multiedit|replace|create|delete)/i;

function isWriteTool(name) {
  return typeof name === 'string' && WRITE_TOOL_RE.test(name);
}

const SUBAGENT_TOOL_RE = /^(task|subagent|delegate|invoke_subagent)$/i;

function isSubagentTool(name) {
  return typeof name === 'string' && SUBAGENT_TOOL_RE.test(name);
}

function textFromBlocks(blocks) {
  if (!Array.isArray(blocks)) return '';
  return blocks
    .filter((b) => b && typeof b.text === 'string' && (b.type === 'text' || b.type === undefined))
    .map((b) => b.text)
    .join('');
}

// OpenCode V1/V2 payloads carry the last user prompt in different shapes;
// be permissive and never fail.
function extractLastUserPrompt(event) {
  try {
    if (!event || typeof event !== 'object') return '';
    const prompt = event.prompt;
    if (typeof prompt === 'string' && prompt) return prompt;
    if (prompt && typeof prompt === 'object' && typeof prompt.text === 'string' && prompt.text) return prompt.text;
    if (typeof event.lastUserInput === 'string' && event.lastUserInput) return event.lastUserInput;
    if (Array.isArray(event.messages)) {
      for (let i = event.messages.length - 1; i >= 0; i--) {
        const msg = event.messages[i];
        if (!msg || msg.role !== 'user') continue;
        if (typeof msg.content === 'string' && msg.content) return msg.content;
        const fromContent = textFromBlocks(msg.content);
        if (fromContent) return fromContent;
        const fromParts = textFromBlocks(msg.parts);
        if (fromParts) return fromParts;
        if (typeof msg.text === 'string' && msg.text) return msg.text;
        return '';
      }
    }
    return '';
  } catch (e) {
    return '';
  }
}

// Append the subagent rules to a subagent tool's prompt (never block it).
function attachSubagentText(args) {
  if (!args || typeof args !== 'object') return;
  const key = typeof args.prompt === 'string' ? 'prompt'
    : typeof args.Prompt === 'string' ? 'Prompt' : null;
  if (!key) return;
  const extra = buildSubagentText(findRepoRootCached());
  if (!extra || args[key].includes(extra)) return;
  args[key] = `${args[key]}\n\n---\n${extra}`;
}

function warnWith(ctx, message) {
  try {
    if (ctx.client && ctx.client.app && typeof ctx.client.app.log === 'function') {
      ctx.client.app.log({ body: { service: 'project-suite', level: 'warn', message } });
      return;
    }
  } catch (e) {
    // fall through to console
  }
  console.warn('[project-suite] ' + message);
}

export default {
  id: 'project-suite',

  async setup(ctx) {
    const commands = readCommands();
    const skills = readSkills();

    await ctx.skill.transform((editor) => {
      for (const skill of skills) editor.add(skill);
    });

    await ctx.command.transform((editor) => {
      for (const command of commands) {
        editor.add({
          name: command.name,
          description: command.description,
          execute: async ({ sessionID, prompt, delivery }) => {
            if (command.name === 'modo') persistMode(prompt?.text);
            const withoutMentions = (items) => items?.map(({ mention, ...item }) => item);
            await ctx.session.prompt({
              ...prompt,
              sessionID,
              text: withArguments(command.template, prompt?.text),
              files: withoutMentions(prompt?.files),
              agents: withoutMentions(prompt?.agents),
              skills: withoutMentions(prompt?.skills),
              delivery,
            });
          },
        });
      }
    });

    // Append the ruleset to the system prompt every turn. V2 hands over owned
    // system parts, so push one instead of rewriting the tail of another.
    // Summary compaction runs its own hook with the same event shape; without
    // it the compaction request misses the ruleset and the provider prompt cache.
    const addRuleset = (event, includeGraphContext) => {
      const repoRoot = findRepoRootCached();
      ensureModeFile(repoRoot);
      const text = buildSessionText(repoRoot, null);
      if (text) event.system.push({ type: 'text', text });
      if (includeGraphContext) {
        const promptText = extractLastUserPrompt(event);
        if (promptText) {
          const graphCtx = buildPromptGraphContext(repoRoot, promptText, getToolsConfig(repoRoot));
          if (graphCtx && graphCtx.context) event.system.push({ type: 'text', text: graphCtx.context });
        }
      }
    };
    await ctx.session.hook('context', (event) => addRuleset(event, true));
    await ctx.session.hook('compaction', (event) => addRuleset(event, false));

    // Guardrails shared with the Claude Code and Antigravity hooks: block
    // spec writes, lint the edited file, and gate the idle stop.
    const continuedSessions = new Set();

    await ctx.tool.hook('execute.before', (event) => {
      const sessionID = event && event.sessionID;
      if (sessionID) continuedSessions.delete(sessionID);
      if (isSubagentTool(event && event.tool)) {
        attachSubagentText(event && (event.input || event.args));
        return;
      }
      if (!isWriteTool(event && event.tool)) return;
      const repoRoot = repoRootForFile(editedFilePath(event.input), findRepoRootCached());
      const result = checkSpecWriteGuard(repoRoot, editedFilePath(event.input), getToolsConfig(repoRoot));
      if (!result.allowed) throw new Error(result.reason);
      backupPlanFile(repoRoot, editedFilePath(event.input));
    });

    await ctx.tool.hook('execute.after', (event) => {
      if (!event || event.status === 'error' || !isWriteTool(event.tool)) return;
      const repoRoot = repoRootForFile(editedFilePath(event.input), findRepoRootCached());
      const result = runPostEditLint(repoRoot, editedFilePath(event.input), getToolsConfig(repoRoot));
      if (!result.ok) {
        event.result = {
          ...event.result,
          metadata: { ...(event.result && event.result.metadata), lint: result },
        };
      }
    });

    const controller = new AbortController();
    void (async () => {
      for await (const event of ctx.event.subscribe({ types: ['session.idle'], signal: controller.signal })) {
        const sessionID = (event.properties && event.properties.sessionID) || event.sessionID;
        if (!sessionID) {
          continuedSessions.clear();
          continue;
        }
        const repoRoot = findRepoRootCached();
        const gate = evaluateStopGate(
          repoRoot,
          getToolsConfig(repoRoot),
          continuedSessions.has(sessionID)
        );
        if (gate.action === 'warn') {
          warnWith(ctx, gate.reason);
          continue;
        }
        if (gate.action !== 'block') continue;
        // One synthetic nudge per session; the next idle must not loop.
        continuedSessions.add(sessionID);
        await ctx.session.synthetic({ sessionID, text: gate.reason });
      }
    })().catch(() => {});
    return () => controller.abort();
  },

  // OpenCode V1: same three behaviors, as hooks on the V1 hook names.
  async server({ client } = {}) {
    const log = (level, message) => {
      try { client && client.app && client.app.log({ body: { service: 'project-suite', level, message } }); } catch (e) {}
    };

    return {
      // Register slash commands + skills directory so opencode discovers them.
      config: async (config) => {
        if (!config.command) config.command = {};
        for (const command of readCommands()) {
          config.command[command.name] = { description: command.description, template: command.template };
        }

        config.skills = config.skills || {};
        config.skills.paths = config.skills.paths || [];
        if (!config.skills.paths.includes(skillsDir)) {
          config.skills.paths.push(skillsDir);
        }
      },

      // Append the mode ruleset to the system prompt every turn.
      'experimental.chat.system.transform': async (input, output) => {
        const repoRoot = findRepoRootCached();
        ensureModeFile(repoRoot);
        const text = buildSessionText(repoRoot, null);
        if (text) output.system.push(text);
        const promptText = extractLastUserPrompt(input) || extractLastUserPrompt(output);
        if (promptText) {
          const graphCtx = buildPromptGraphContext(repoRoot, promptText, getToolsConfig(repoRoot));
          if (graphCtx && graphCtx.context) output.system.push(graphCtx.context);
        }
      },

      // Persist `/modo <nivel>` — opencode drops the plugin-name prefix from
      // command invocations, so the command here is bare "modo".
      'command.execute.before': async (input) => {
        if (!input || input.command !== 'modo') return;
        persistMode(input.arguments);
        log('info', 'project-suite modo ' + normalizeMode(input.arguments || ''));
      },

      // Same guardrails as V2, on the V1 hook names. Only write tools are gated.
      'tool.execute.before': async (input, output) => {
        if (isSubagentTool(input && input.tool)) {
          attachSubagentText((output && output.args) || (input && input.args));
          return;
        }
        if (!isWriteTool(input && input.tool)) return;
        const args = (output && output.args) || (input && input.args) || {};
        const repoRoot = repoRootForFile(editedFilePath(args), findRepoRootCached());
        const result = checkSpecWriteGuard(repoRoot, editedFilePath(args), getToolsConfig(repoRoot));
        if (!result.allowed) throw new Error(result.reason);
        backupPlanFile(repoRoot, editedFilePath(args));
      },

      'tool.execute.after': async (input, output) => {
        if (!isWriteTool(input && input.tool)) return;
        const args = (output && output.args) || (input && input.args) || {};
        const repoRoot = repoRootForFile(editedFilePath(args), findRepoRootCached());
        const result = runPostEditLint(repoRoot, editedFilePath(args), getToolsConfig(repoRoot));
        if (!result.ok) log('warn', `${result.tool}: ${result.output}`);
      },

      // V1 has no 'session.idle' hook key: idle arrives on the event stream.
      event: async ({ event } = {}) => {
        if (!event || event.type !== 'session.idle') return;
        const repoRoot = findRepoRootCached();
        const gate = evaluateStopGate(repoRoot, getToolsConfig(repoRoot));
        if (gate.action !== 'allow') log(gate.action === 'block' ? 'error' : 'warn', gate.reason);
      },
    };
  },
};

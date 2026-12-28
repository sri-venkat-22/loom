"""The messages loom's web UI and its server send each other over the /ws WebSocket.

Every message is a JSON object whose "type" is one of the names below. The browser's copy
of this list is loom/web/frontend/src/lib/protocol.ts, and a test checks the two match.

Server to browser:

  session        {version, model, weak_model, edit_format, cwd, files, read_only_files,
                  commands: [{cmd, desc}], tokens: {sent, received}, cost, project,
                  phase, phases: [{key, title, status}], conversation, branch,
                  permission_mode, busy}
                 The current state. Sent first on every connection and again when it changes.
                 project is the /project idea (null without one), phase the key of the
                 phase it's in (null when there's none or it's complete), and each phase's
                 status pending, running, review or approved. conversation is the id of
                 the saved conversation the chat is. branch is the git branch, or null
                 outside a repo or on a detached HEAD. permission_mode is the agent's
                 ask, accept-edits, plan or bypass, or null when the coder has none.
  conversation   {id, title}                The chat is now another conversation, like
                                            one /resume continues: clear it, and the
                                            messages that follow show that one.
  user           {text}                     A message the user sent, as loom received it.
  turn_start     {turn_id}                  loom started working on the user's message.
  turn_end       {turn_id, status}          It stopped: status is done or cancelled.
  assistant_delta {id, text, reasoning, replace}
                 Streamed text of assistant message id: its answer and its thinking,
                 appended, or replacing both when replace.
  assistant_end  {id}                       That message is complete.
  system         {level, text}              A line of loom output: info, warning or error.
  tool_start     {id, name, detail, args}   The agent called a tool: its card shows
                                            name(detail), and args (JSON) when expanded.
  tool_output    {id, lines, error, styles} Result lines shown under the card. styles has
                                            done, warning, error, bold, dim or null per line.
  tool_end       {id, status, output}       The call finished: done or failed. output is
                                            what the model got back.
  diff           {id, tool_id, file, lines: [{kind, old, new, text}]}
                 A unified diff, on tool_id's card if it has one. kind is add, del, ctx,
                 gap (between hunks) or note; old and new are line numbers or null.
  ask            {ask_id, kind, question, choices: [{value, label}], default, subject,
                  tool_id, checkpoint, plan, stack, design}
                 loom waits for an answer. kind is confirm, permission, choice, checkpoint,
                 plan, stack, design, prompt or edit; a prompt's answer is free text and
                 default prefills it. subject is what it's about, like a command, and
                 tool_id the card it belongs on. A checkpoint reviews a /project phase,
                 and checkpoint is {phase, title, document, document_title, verdict, next,
                 next_title}. A plan approves the plan the agent made in plan mode, plan
                 is {text, path} (the markdown and where it's saved), and a "keep planning"
                 answer may carry the user's feedback on the lines after it. A stack ask
                 shows the Phase 2 tech stack comparison card, stack is {recommendation,
                 reason, options, dropped, warning}. A design ask shows the Phase 3
                 DesignPicker card, design is {brief, source, can_revise, variants}. An
                 edit asks for the new text of the document at subject, whose text is
                 default.
  ask_resolved   {ask_id, value}            The question was answered.
  terminal       {text, start}              Output of a command like /run, for the side
                                            pane's terminal; start begins a new command.
  checkpoints    {conversation, git, items: [{id, number, time, prompt, kind, conversation,
                  turn_id}]}
                 Where /rewind can go back to in the conversation, newest first, sent when
                 it changes. number is what /rewind N takes (1 is the newest), prompt the
                 request it was taken before, kind request, phase (a /project phase),
                 step (--checkpoint-steps) or rewind (before a rewind), conversation
                 whether it can rewind the conversation too (only before a request), and
                 turn_id the turn it was taken in, or null when that wasn't in this
                 browser session. git is false without a git repo, when a rewind only
                 covers the files the agent edited.
  timeline       {available, idea, created, current, complete, template, tdd, workers,
                  deployment, totals, phases, decisions}
                 The /project dashboard's view of the project, sent when it changes.
                 available is false without a project. current is the key of the phase
                 it's in (null when complete), template the {name, source} it started
                 from or null, tdd whether Building is test-driven, deployment the
                 latest /project ship ({provider, title, app, region, url, healthy, smoke,
                 time, source, pr, release, tag, rolled_back, rolled_back_to}) or null,
                 totals the project's
                 metrics ({runs, seconds, cost, tokens_sent, tokens_received, commits})
                 and decisions the ones of no phase. Each phase is {key, number, title,
                 agent, document, document_title, produces, status, stale, verdict,
                 current, metrics, run_log, fix_rounds, decisions, history, checks,
                 spec}: run_log has one entry per run of an agent, {run, started,
                 finished, seconds, cost, tokens_sent, tokens_received, base, head,
                 commits, verdict, outcome}, outcome done, stopped or failed; with
                 test-driven Building also step ("acceptance tests" or "build"), and for
                 a build its attempts ([{attempt, passed, seconds, cost, restored}]),
                 result and skips. decisions are {id, time, phase, source, kind, text,
                 reason}, history entries {time, phase, event, note}, checks the
                 template's checks after its last run, {command, passed}, and spec
                 test-driven Building's acceptance tests, {status, document, tests,
                 locked}, or null. Building also has packages, its work packages when
                 builders build them in parallel: [{id, title, status, wave, cost, runs,
                 attempts, error}], status pending, running, built, merged, failed or
                 stopped; and workers, how many build at once.

  task           {agent_id, parent_id, batch, number, description, agent, model, prompt,
                  status, summary, tool_uses, tokens, cost, seconds}
                 A sub-agent's task (the agent's task tool) started or finished. Its Task
                 card is the tool card parent_id. status is pending, running, done,
                 incomplete, denied, interrupted, stopped or failed, and summary says how it
                 ended, like "Done (12 tool uses · 31k tokens · 40s)". Tasks the agent
                 started in one reply run at once and share a batch.

Browser to server:

  input          {text}                     The user's next message or /command.
  answer         {ask_id, value}            The answer to an ask.
  cancel         {}                         Stop the current work, like Esc in the terminal.
  mode           {mode}                     Switch the permission mode, like Shift-Tab in
                                            the terminal.
  stop_task      {agent_id}                 Stop one running task; the agent carries on
                                            with what it reported.

Messages from a parallel builder (loom/parallel.py) also carry worker, the id of the work
package it builds: assistant_delta, assistant_end, system, tool_start, tool_output,
tool_end and diff. The chat shows each builder's in a lane of its own. Its questions come
from the main thread, as asks without worker.

Messages from a sub-agent (loom/subagents.py) carry agent_id, its task's number, and
parent_id, its Task card: system, tool_start, tool_output, tool_end and diff. The chat nests
them in the Task card. Its questions are asks whose tool_id is its card.

On connecting, the browser gets the session, the latest timeline and checkpoints, followed
by every other message so far, so a reloaded page shows the whole conversation.

The rewind dialog reads what changed since a checkpoint from GET /api/checkpoints/ID, and
rewinds by sending the input /rewind ID code|conversation|both --yes.
"""

PROTOCOL_VERSION = 1

SERVER_EVENTS = (
    "session",
    "conversation",
    "user",
    "turn_start",
    "turn_end",
    "assistant_delta",
    "assistant_end",
    "system",
    "tool_start",
    "tool_output",
    "tool_end",
    "diff",
    "ask",
    "ask_resolved",
    "terminal",
    "timeline",
    "checkpoints",
    "task",
)

CLIENT_EVENTS = (
    "input",
    "answer",
    "cancel",
    "mode",
    "stop_task",
)

LEVELS = ("info", "warning", "error")
ASK_KINDS = (
    "confirm",
    "permission",
    "choice",
    "checkpoint",
    "plan",
    "stack",
    "design",
    "prompt",
    "edit",
)
PHASE_STATUSES = ("pending", "running", "review", "approved")
TURN_STATUSES = ("done", "cancelled")
TOOL_STATUSES = ("done", "failed")
# Longest tool result the browser gets, for an expanded card
MAX_TOOL_OUTPUT = 20_000
DIFF_LINE_KINDS = ("add", "del", "ctx", "gap", "note")
RUN_OUTCOMES = ("done", "stopped", "failed")
CHECKPOINT_KINDS = ("request", "phase", "step", "rewind")
TASK_STATUSES = (
    "pending",
    "running",
    "done",
    "incomplete",
    "denied",
    "interrupted",
    "stopped",
    "failed",
)


def event(type, **payload):
    """A server-to-browser message."""
    if type not in SERVER_EVENTS:
        raise ValueError(f"Unknown event type: {type}")
    return dict(type=type, **payload)

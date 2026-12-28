// The messages loom's server and this frontend send each other over /ws. The server's copy,
// with what each one means, is loom/web/backend/protocol.py; a test checks the two match.

export const PROTOCOL_VERSION = 1;

export type Level = "info" | "warning" | "error";
export type AskKind =
  | "confirm"
  | "permission"
  | "choice"
  | "checkpoint"
  | "plan"
  | "stack"
  | "design"
  | "prompt"
  | "edit";
export type PhaseStatus = "pending" | "running" | "review" | "approved";
export type PermissionMode = "ask" | "accept-edits" | "plan" | "bypass";

export interface Phase {
  key: string;
  title: string;
  status: PhaseStatus;
}

// The /project phase a checkpoint reviews
export interface Checkpoint {
  phase: string;
  title: string;
  document: string;
  document_title: string;
  verdict: string | null;
  next: string | null;
  next_title: string | null;
}
export type TurnStatus = "done" | "cancelled";

// The plan the agent made in plan mode, which a plan ask approves
export interface PlanInfo {
  // Markdown
  text: string;
  // Where it's saved, like .loom/plans/20261004-101500-add-a-flag.md, or null
  path: string | null;
}

// The /project dashboard's timeline

export type RunOutcome = "done" | "stopped" | "failed";

// What runs of a phase's agent added up to, or the whole project's
export interface Metrics {
  runs: number;
  seconds: number;
  cost: number;
  tokens_sent: number;
  tokens_received: number;
  commits: number;
}

// One run of a phase's agent. base and head are the commits HEAD was at before and after.
export interface RunEntry {
  run: number;
  started: string;
  finished: string;
  seconds: number;
  cost: number;
  tokens_sent: number;
  tokens_received: number;
  base: string | null;
  head: string | null;
  commits: number;
  verdict: string | null;
  outcome: RunOutcome;
  // Test-driven Building: which step the run was, and a build's tries
  step?: "acceptance tests" | "build";
  attempts?: Attempt[];
  // How a build ended: passed, failed, budget, not_run or stopped
  result?: string;
  // Test changes that skip tests or expect them to fail
  skips?: string[];
}

// A try of test-driven Building: the agent built, then loom ran the tests
export interface Attempt {
  attempt: number;
  // null when the tests weren't run
  passed: boolean | null;
  seconds: number;
  cost: number;
  // Locked tests loom put back
  restored: string[];
}

// Test-driven Building's acceptance tests
export interface Spec {
  status: "pending" | "review" | "approved";
  document: string;
  tests: string[];
  locked: boolean;
}

export interface Decision {
  id: number;
  time: string;
  phase: string | null;
  source: string;
  kind: string;
  text: string;
  reason: string | null;
}

export interface HistoryEntry {
  time: string;
  phase?: string;
  event: string;
  note?: string;
}

export interface PhaseTimeline {
  key: string;
  number: number;
  title: string;
  agent: string;
  document: string;
  document_title: string;
  produces: string;
  status: PhaseStatus;
  // Pending again because an earlier phase was redone
  stale: boolean;
  verdict: string | null;
  // The phase the project is in
  current: boolean;
  metrics: Metrics;
  run_log: RunEntry[];
  // How often a failing test report sent the project back to it
  fix_rounds: number;
  decisions: Decision[];
  history: HistoryEntry[];
  // The template's checks after its last run
  checks: { command: string; passed: boolean }[];
  // Building's acceptance tests, when it's test-driven
  spec: Spec | null;
  // Building's work packages, when builders build them in parallel
  packages: WorkPackage[];
}

export type PackageStatus = "pending" | "running" | "built" | "merged" | "failed" | "stopped";

export interface WorkPackage {
  id: string;
  title: string;
  status: PackageStatus;
  wave: number | null;
  cost: number;
  runs: number;
  attempts: number | null;
  error: string | null;
}

// What /project ship did last: a deploy, a pull request or a release
export interface Deployment {
  provider: string | null;
  title: string | null;
  app: string | null;
  region: string | null;
  url: string | null;
  // Whether the smoke test passed, and what it got
  healthy: boolean | null;
  smoke: string | null;
  time: string;
  source: string;
  pr: string | null;
  release: string | null;
  tag: string | null;
  rolled_back: string | null;
  rolled_back_to: string | null;
}

export interface Timeline {
  // False without a project
  available: boolean;
  idea: string | null;
  created: string | null;
  // The phase it's in, or null when it's complete
  current: string | null;
  complete: boolean;
  // The template it started from, if any, and whether Building is test-driven
  template: { name: string; source: string } | null;
  tdd: boolean;
  // How many builders build at once, when the founder set it with /project workers
  workers: number | null;
  // The latest /project ship, or null
  deployment: Deployment | null;
  totals: Metrics | null;
  phases: PhaseTimeline[];
  // The decisions of no phase
  decisions: Decision[];
}

export interface Command {
  cmd: string;
  desc: string;
}

export interface SessionEvent {
  type: "session";
  version: string;
  model: string;
  weak_model: string;
  edit_format: string;
  cwd: string;
  files: string[];
  read_only_files: string[];
  commands: Command[];
  tokens: { sent: number; received: number };
  cost: number;
  // The /project idea, or null without a project
  project: string | null;
  // The phase the project is in, or null when there's none or it's complete
  phase: string | null;
  phases: Phase[];
  // The id of the saved conversation the chat is
  conversation: string | null;
  // The git branch, or null outside a repo or on a detached HEAD
  branch: string | null;
  // The agent's permission mode, or null when the coder has none
  permission_mode: PermissionMode | null;
  busy: boolean;
}

// Messages from a parallel builder say which work package it builds; the chat shows each
// builder's in its own lane. A sub-agent's say which task it is (agent_id, the task's
// number) and the Task card they belong in (parent_id); the chat nests them there.
export interface FromWorker {
  worker?: string | null;
  agent_id?: string | null;
  parent_id?: string | null;
}

export interface UserEvent {
  type: "user";
  text: string;
}

export interface TurnStartEvent {
  type: "turn_start";
  turn_id: string;
}

export interface TurnEndEvent {
  type: "turn_end";
  turn_id: string;
  status: TurnStatus;
}

export interface AssistantDeltaEvent extends FromWorker {
  type: "assistant_delta";
  id: string;
  // The answer and the model's thinking: appended, or replacing both when replace
  text: string;
  reasoning: string;
  replace: boolean;
}

export interface AssistantEndEvent extends FromWorker {
  type: "assistant_end";
  id: string;
}

export interface SystemEvent extends FromWorker {
  type: "system";
  level: Level;
  text: string;
}

export type ToolStatus = "done" | "failed";
export type LineStyle = "done" | "warning" | "error" | "bold" | "dim" | null;

export interface ToolStartEvent extends FromWorker {
  type: "tool_start";
  id: string;
  name: string;
  detail: string;
  // The call's arguments as pretty JSON, or null
  args: string | null;
}

export interface ToolOutputEvent extends FromWorker {
  type: "tool_output";
  id: string;
  lines: string[];
  error: boolean;
  styles: LineStyle[];
}

export interface ToolEndEvent extends FromWorker {
  type: "tool_end";
  id: string;
  status: ToolStatus;
  // What the model got back
  output: string;
}

export interface DiffLine {
  kind: "add" | "del" | "ctx" | "gap" | "note";
  old: number | null;
  new: number | null;
  text: string;
}

export interface DiffEvent extends FromWorker {
  type: "diff";
  id: string;
  // The card it belongs on, or null
  tool_id: string | null;
  file: string;
  lines: DiffLine[];
}

export interface Choice {
  value: string;
  label: string;
}

export interface StackOption {
  name: string;
  template: string | null;
  tested?: boolean;
  language: string;
  app_type: string;
  hosting_target: string;
  hosting_limits: string;
  card_needed: boolean;
  last_checked: string;
  pros: string[];
  cons: string[];
  best_fit: string;
  recommended: boolean;
}

export interface StackDropped {
  name: string;
  reason: string;
}

export interface StackInfo {
  recommendation: string;
  reason: string;
  options: StackOption[];
  dropped: StackDropped[];
  warning: string;
}

export interface DesignBrief {
  idea: string;
  main_screen: string;
  secondary_screens: string[];
  devices: string;
  tone: string;
  colors: string;
}

export interface DesignVariant {
  id: string;
  title: string;
  style: string;
  notes: string;
  source: string;
  html: string;
  html_path: string;
  notes_path: string;
  screenshot_path: string | null;
}

export interface DesignInfo {
  brief: DesignBrief;
  source: string;
  can_revise: boolean;
  variants: DesignVariant[];
}

export interface AskEvent {
  type: "ask";
  ask_id: string;
  kind: AskKind;
  question: string;
  choices: Choice[];
  default: string;
  // What it's about, like a command to run
  subject: string | null;
  // The card of the tool call that needs the answer
  tool_id: string | null;
  checkpoint: Checkpoint | null;
  plan: PlanInfo | null;
  stack: StackInfo | null;
  design: DesignInfo | null;
}

export interface AskResolvedEvent {
  type: "ask_resolved";
  ask_id: string;
  // null when the question was dropped, by Esc or loom stopping
  value: string | null;
}

// The chat is now another conversation, like one /resume continues: clear it, and the
// messages that follow show that one
export interface ConversationEvent {
  type: "conversation";
  id: string;
  title: string;
}

// Output of a command like /run, for the side pane's terminal
export interface TerminalEvent {
  type: "terminal";
  text: string;
  // A new command starts
  start: boolean;
}

// The /project dashboard's view of the project, sent when it changes
export interface TimelineEvent extends Timeline {
  type: "timeline";
}

// What a checkpoint was taken before: a request, a /project phase, an agent step
// (--checkpoint-steps) or a rewind
export type CheckpointKind = "request" | "phase" | "step" | "rewind";

export interface CheckpointItem {
  id: string;
  // What /rewind N takes: 1 is the newest
  number: number;
  time: string | null;
  prompt: string;
  kind: CheckpointKind;
  // Whether it can rewind the conversation too, not just the code
  conversation: boolean;
  // The turn it was taken in, or null when that wasn't in this browser session
  turn_id: string | null;
}

// Where /rewind can go back to in the conversation, newest first
export interface CheckpointsEvent {
  type: "checkpoints";
  conversation: string;
  // False without a git repo: a rewind only covers the files the agent edited
  git: boolean;
  items: CheckpointItem[];
}

export type TaskStatus =
  "pending" | "running" | "done" | "incomplete" | "denied" | "interrupted" | "stopped" | "failed";

// A sub-agent's task (the agent's task tool) started or finished. Its Task card is the
// tool card parent_id. Tasks started in one reply run at once and share a batch.
export interface TaskEvent {
  type: "task";
  agent_id: string;
  parent_id: string;
  batch: string;
  number: number;
  description: string;
  // The agent type, like explore
  agent: string;
  model: string;
  prompt: string;
  status: TaskStatus;
  // How it ended, like "Done (12 tool uses · 31k tokens · 40s)", once it has
  summary: string;
  tool_uses: number;
  tokens: number;
  cost: number;
  seconds: number;
}

export type ServerEvent =
  | SessionEvent
  | TimelineEvent
  | UserEvent
  | TurnStartEvent
  | TurnEndEvent
  | AssistantDeltaEvent
  | AssistantEndEvent
  | SystemEvent
  | ToolStartEvent
  | ToolOutputEvent
  | ToolEndEvent
  | DiffEvent
  | AskEvent
  | AskResolvedEvent
  | TerminalEvent
  | ConversationEvent
  | CheckpointsEvent
  | TaskEvent;

export type ClientEvent =
  | { type: "input"; text: string }
  | { type: "answer"; ask_id: string; value: string }
  | { type: "cancel" }
  // Switch the permission mode, like Shift-Tab in the terminal
  | { type: "mode"; mode: PermissionMode }
  // Stop one running task; the agent carries on with what it reported
  | { type: "stop_task"; agent_id: string };

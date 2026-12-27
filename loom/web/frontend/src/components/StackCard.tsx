import { useState } from "react";

import { answer, answerSummary, useOtherStack } from "../lib/asks";
import type { AskEntry } from "../store/session";
import { ActionButton } from "./Buttons";

// Tech stack comparison card for Phase 2 (shown between Planning and Design).
export function StackCard({ entry }: { entry: AskEntry }) {
  const { ask } = entry;
  const info = ask.stack;
  const pending = entry.answer === undefined;
  const [customStack, setCustomStack] = useState("");

  if (!info) return null;

  const choiceFor = (name: string, index: number) =>
    ask.choices.find((c) => c.value === `${index + 1} ${name}`) ?? ask.choices[index];
  const otherChoice = ask.choices.find((c) => c.value === "other");
  const gridClass = info.options.length > 1 ? "grid gap-3 md:grid-cols-2" : "grid gap-3";

  return (
    <div className="flex flex-col gap-3.5 rounded-[14px] border border-primary/35 bg-primary/5 px-[18px] py-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] font-semibold uppercase tracking-[0.07em] text-primary">
          Tech Stack Comparison
        </span>
        <span className="ml-auto rounded-full bg-success/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-add">
          recommended: {info.recommendation}
        </span>
      </div>

      <div className="text-[14px] text-soft">{info.reason}</div>

      <div className={gridClass}>
        {info.options.map((option, index) => {
          const choice = choiceFor(option.name, index);
          const given = entry.answer;
          const selected =
            !pending &&
            typeof given === "string" &&
            (given === choice?.value || given.endsWith(` ${option.name}`));
          return (
            <div
              key={option.name}
              className={`flex flex-col gap-2 rounded-[10px] border px-3.5 py-3 text-[13px] ${
                option.recommended || selected
                  ? "border-primary/50 bg-background"
                  : "border-border bg-background"
              }`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-[14px] font-semibold text-foreground">
                  {option.name}
                </span>
                {option.recommended && (
                  <span className="rounded-full bg-primary/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-primary">
                    Best pick
                  </span>
                )}
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
                    option.tested ? "bg-success/15 text-add" : "bg-warning/15 text-warning"
                  }`}
                >
                  {option.tested ? "Tested preset" : "Custom"}
                </span>
                {selected && (
                  <span className="ml-auto text-[11px] font-semibold text-success">✓ Selected</span>
                )}
              </div>

              <div className="text-[12px] text-muted-foreground">
                Template: <span className="font-mono text-soft">{option.template ?? "none"}</span> ·{" "}
                {option.language}
              </div>

              <div className="text-[12.5px] text-soft">
                <span className="font-semibold text-foreground">Best fit:</span> {option.best_fit}
              </div>

              <div className="text-[12px] text-muted-foreground">
                <span className="font-semibold text-soft">Hosting:</span> {option.hosting_target} —{" "}
                {option.hosting_limits}
              </div>

              <div className="text-[12px] text-muted-foreground">
                Card needed: {option.card_needed ? "yes" : "no"} · Checked {option.last_checked}
              </div>

              <div className="text-[12px]">
                <div className="font-semibold text-add">Pros</div>
                <ul className="ml-4 list-disc text-soft">
                  {option.pros.map((pro, i) => (
                    <li key={i}>{pro}</li>
                  ))}
                </ul>
              </div>

              <div className="text-[12px]">
                <div className="font-semibold text-warning">Cons</div>
                <ul className="ml-4 list-disc text-muted-foreground">
                  {option.cons.map((con, i) => (
                    <li key={i}>{con}</li>
                  ))}
                </ul>
              </div>

              {pending && choice && (
                <div className="mt-auto pt-2">
                  <ActionButton
                    variant={option.recommended ? "primary" : "secondary"}
                    hint={String(index + 1)}
                    onClick={() => answer(ask, choice.value)}
                    className="w-full justify-center"
                  >
                    Select {option.name}
                  </ActionButton>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {info.dropped.length > 0 && (
        <div className="rounded-lg border border-border bg-background/70 px-3 py-2 text-[12px] text-muted-foreground">
          <span className="font-semibold text-soft">Filtered out:</span>{" "}
          {info.dropped.map((d) => `${d.name} (${d.reason})`).join(" · ")}
        </div>
      )}

      {pending && otherChoice && (
        <div className="flex flex-col gap-2 border-t border-border pt-2.5">
          <span className="text-[12px] text-warning">{info.warning}</span>
          <div className="flex gap-2">
            <input
              value={customStack}
              onChange={(event) => setCustomStack(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  useOtherStack(ask, customStack);
                }
              }}
              placeholder="Describe custom stack, e.g. Go + HTMX or Astro (optional)"
              aria-label="Custom tech stack"
              className="min-w-0 flex-1 rounded-lg border border-border-strong bg-background px-3 py-1.5 text-[13px] outline-none placeholder:text-dim"
            />
            <ActionButton
              variant="secondary"
              hint="o"
              onClick={() => useOtherStack(ask, customStack)}
            >
              Other (custom)
            </ActionButton>
          </div>
        </div>
      )}

      {!pending && (
        <div
          className={`text-[13px] ${
            answerSummary(ask, entry.answer, false).ok ? "text-success" : "text-warning"
          }`}
        >
          {answerSummary(ask, entry.answer, false).text}
        </div>
      )}
    </div>
  );
}

import { useState } from "react";

import { answer, answerSummary, changeDesign } from "../lib/asks";
import type { AskEntry } from "../store/session";
import { useUi } from "../store/ui";
import { ActionButton } from "./Buttons";

// Side-by-side design picker for Phase 3.
// SECURITY: generated HTML is rendered strictly inside `<iframe sandbox="" srcDoc={...} />`
// — no allow-scripts and no allow-same-origin — so mockups can never execute scripts or
// access the Loom page.
export function DesignPicker({ entry }: { entry: AskEntry }) {
  const { ask } = entry;
  const info = ask.design;
  const pending = entry.answer === undefined;
  const [feedback, setFeedback] = useState("");
  const openInViewer = useUi((state) => state.openInViewer);

  if (!info) return null;

  const choiceFor = (id: string, index: number) =>
    ask.choices.find((c) => c.value === `${index + 1} ${id}`) ?? ask.choices[index];
  const changeChoice = ask.choices.find((c) => c.value.startsWith("change"));
  const gridClass =
    info.variants.length >= 3
      ? "grid gap-3 grid-cols-1 md:grid-cols-2 lg:grid-cols-3"
      : info.variants.length === 2
        ? "grid gap-3 grid-cols-1 md:grid-cols-2"
        : "grid gap-3 grid-cols-1";

  return (
    <div className="flex flex-col gap-3.5 rounded-[14px] border border-primary/35 bg-primary/5 px-[18px] py-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] font-semibold uppercase tracking-[0.07em] text-primary">
          Design Choice · {info.brief.main_screen}
        </span>
        <span
          className={`ml-auto rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold ${
            info.source === "stitch" ? "bg-success/15 text-add" : "bg-warning/15 text-warning"
          }`}
        >
          {info.source === "stitch" ? "Google Stitch" : "HTML Mockup Fallback"}
        </span>
      </div>

      <div className="text-[13px] text-muted-foreground">
        <span className="font-semibold text-soft">Brief:</span> {info.brief.devices} ·{" "}
        {info.brief.tone} · {info.brief.colors}
      </div>

      <div className={gridClass}>
        {info.variants.map((variant, index) => {
          const choice = choiceFor(variant.id, index);
          const given = entry.answer;
          const selected =
            !pending &&
            typeof given === "string" &&
            (given === choice?.value || given.endsWith(` ${variant.id}`));

          return (
            <div
              key={variant.id}
              className={`flex flex-col gap-2.5 rounded-[10px] border bg-background p-3 ${
                selected ? "border-primary/60" : "border-border"
              }`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-[13.5px] font-semibold text-foreground">
                  {variant.title}
                </span>
                <span className="text-[11px] font-mono text-dim">{variant.id}</span>
                {selected && (
                  <span className="ml-auto text-[11px] font-semibold text-success">✓ Selected</span>
                )}
              </div>

              {variant.screenshot_path ? (
                <img
                  src={`/api/designs/${encodeURIComponent(variant.id)}/screenshot`}
                  alt={`${variant.title} preview`}
                  className="h-[220px] w-full rounded-lg border border-border bg-card object-cover object-top"
                />
              ) : (
                <div className="overflow-hidden rounded-lg border border-border bg-white">
                  <iframe
                    sandbox=""
                    srcDoc={variant.html}
                    title={`Preview of ${variant.title}`}
                    className="h-[220px] w-full border-0"
                  />
                </div>
              )}

              {variant.style && <div className="text-[12px] text-soft">{variant.style}</div>}
              {variant.notes && (
                <div className="line-clamp-3 text-[11.5px] text-muted-foreground">
                  {variant.notes}
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2 text-[11px]">
                <button
                  onClick={() => openInViewer(variant.html_path)}
                  className="rounded border border-border px-1.5 py-0.5 font-mono text-dim hover:bg-card hover:text-soft"
                >
                  HTML ↗
                </button>
                <button
                  onClick={() => openInViewer(variant.notes_path)}
                  className="rounded border border-border px-1.5 py-0.5 font-mono text-dim hover:bg-card hover:text-soft"
                >
                  notes ↗
                </button>
              </div>

              {pending && choice && (
                <div className="mt-auto pt-1">
                  <ActionButton
                    variant={index === 0 ? "primary" : "secondary"}
                    hint={String(index + 1)}
                    onClick={() => answer(ask, choice.value)}
                    className="w-full justify-center"
                  >
                    Select {variant.title}
                  </ActionButton>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {pending && changeChoice && info.can_revise && (
        <div className="flex flex-col gap-2 border-t border-border pt-2.5">
          <div className="text-[12px] text-muted-foreground">
            One round of feedback available before locking your pick:
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              value={feedback}
              onChange={(event) => setFeedback(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  changeDesign(ask, feedback);
                }
              }}
              placeholder="What should change? e.g. warmer colors, larger buttons"
              aria-label="Design change feedback"
              className="min-w-0 flex-1 rounded-lg border border-border-strong bg-background px-3 py-1.5 text-[13px] outline-none placeholder:text-dim"
            />
            <ActionButton variant="secondary" hint="c" onClick={() => changeDesign(ask, feedback)}>
              Change this
            </ActionButton>
          </div>
        </div>
      )}

      {!pending && (
        <div
          className={`text-[13px] ${
            answerSummary(ask, entry.answer, false).ok ? "text-success" : "text-muted-foreground"
          }`}
        >
          {answerSummary(ask, entry.answer, false).text}
        </div>
      )}
    </div>
  );
}

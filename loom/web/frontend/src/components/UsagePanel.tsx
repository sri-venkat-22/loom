import { useCallback, useEffect, useState } from "react";

import { type UsageStatus, type UsageSummary, api } from "../lib/api";

// Compact free-tier usage meter showing local estimates for models, Stitch, and deploys.

const BAR_COLOR: Record<UsageStatus, string> = {
  ok: "bg-primary",
  warn: "bg-warning",
  limit: "bg-destructive",
};

const TEXT_COLOR: Record<UsageStatus, string> = {
  ok: "text-dim",
  warn: "text-warning",
  limit: "text-destructive",
};

function MeterBar({ pct, status }: { pct: number | null; status: UsageStatus }) {
  if (pct === null) return null;
  const width = Math.min(100, Math.max(0, pct));
  return (
    <div className="mt-1 flex items-center gap-2">
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-selected">
        <div
          className={`h-full rounded-full transition-all ${BAR_COLOR[status]}`}
          style={{ width: `${width}%` }}
        />
      </div>
      <span className={`shrink-0 font-mono text-[10.5px] ${TEXT_COLOR[status]}`}>
        {Math.round(pct)}%
      </span>
    </div>
  );
}

export function UsagePanel() {
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setUsage(await api.usage());
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <section
      aria-label="Free-tier usage meter"
      className="mx-3.5 my-3 rounded-xl border border-border bg-card p-3"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-[12.5px] font-semibold text-foreground">Usage meter</h3>
            <span className="rounded-full bg-selected px-2 py-px text-[10px] font-medium text-dim">
              local estimates
            </span>
          </div>
          {usage && (
            <p className="mt-0.5 text-[11px] text-dim">
              Checked {usage.last_checked} · daily resets {usage.day_resets} · monthly resets{" "}
              {usage.month_resets}
            </p>
          )}
        </div>
        <button
          onClick={load}
          disabled={loading}
          className="shrink-0 rounded-md border border-border-strong px-2 py-0.5 text-[11px] text-soft hover:bg-bubble disabled:opacity-50"
        >
          {loading ? "…" : "Refresh"}
        </button>
      </div>

      {error && <p className="mt-2 text-[11.5px] text-destructive">{error}</p>}

      {usage && (
        <div className="mt-3 flex flex-col gap-3 text-[11.5px]">
          {usage.warnings.length > 0 && (
            <div className="rounded-lg border border-warning/40 bg-warning/10 px-2.5 py-2 text-[11px] text-warning">
              {usage.warnings.map((w) => (
                <div key={w}>! {w}</div>
              ))}
            </div>
          )}

          <div>
            <div className="mb-1 text-[10.5px] font-medium uppercase tracking-wide text-dim">
              Models ({usage.day_period})
            </div>
            {usage.models.length === 0 ? (
              <p className="text-dim">No model calls recorded yet.</p>
            ) : (
              <ul className="m-0 flex list-none flex-col gap-2 p-0">
                {usage.models.map((row) => {
                  const dLim = row.limits.daily_requests ? `/${row.limits.daily_requests}` : "";
                  return (
                    <li key={row.target}>
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="truncate font-mono text-[11px] text-foreground">
                          {row.target}
                        </span>
                        <span className="shrink-0 text-[11px] text-muted-foreground">
                          {row.day_requests}
                          {dLim} today · {row.month_tokens.toLocaleString()} tok/mo
                        </span>
                      </div>
                      <MeterBar pct={row.pct} status={row.status} />
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div>
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-[10.5px] font-medium uppercase tracking-wide text-dim">
                Stitch generations
              </span>
              <span className="text-[11px] text-muted-foreground">
                {usage.stitch.month_generations}
                {usage.stitch.limit ? `/${usage.stitch.limit}` : ""} this month
              </span>
            </div>
            <MeterBar pct={usage.stitch.pct} status={usage.stitch.status} />
          </div>

          <div>
            <div className="mb-1 text-[10.5px] font-medium uppercase tracking-wide text-dim">
              Deploys (this month)
            </div>
            <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
              {usage.deploys.map((row) => (
                <li key={row.target}>
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="font-mono text-[11px] text-foreground">{row.target}</span>
                    <span className="text-[11px] text-muted-foreground">
                      {row.month_deploys}
                      {row.limit ? `/${row.limit}` : ""} deploys
                    </span>
                  </div>
                  <MeterBar pct={row.pct} status={row.status} />
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}

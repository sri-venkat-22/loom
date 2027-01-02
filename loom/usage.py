"""Local SQLite usage meter for model calls, Stitch generations, and deployments.

All counts are local estimates meant to warn you before hitting free-tier limits.
Default limits live in loom/usage_limits.yml and can be overridden in
~/.loom/usage-limits.yml. Thread-safe so parallel workers can record concurrently.
"""

import fnmatch
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ESTIMATE_LABEL = "Local estimates — compare with provider dashboards"
WARN_THRESHOLD = 0.80
LIMIT_THRESHOLD = 1.00

_DB_LOCK = threading.Lock()
_DEFAULT_CONFIG_PATH = Path(__file__).with_name("usage_limits.yml")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS usage_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cost REAL NOT NULL DEFAULT 0.0
);
CREATE INDEX IF NOT EXISTS idx_usage_events_ts ON usage_events(ts);
CREATE INDEX IF NOT EXISTS idx_usage_events_kind_target ON usage_events(kind, target);
"""


def default_db_path():
    return Path.home() / ".loom" / "usage.db"


def default_override_path():
    return Path.home() / ".loom" / "usage-limits.yml"


def _utc_now(now=None):
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def day_start_utc(now=None):
    current = _utc_now(now)
    return current.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()


def month_start_utc(now=None):
    current = _utc_now(now)
    return current.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()


def next_day_reset(now=None):
    current = _utc_now(now)
    nxt = current.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return nxt.strftime("%Y-%m-%d")


def next_month_reset(now=None):
    current = _utc_now(now)
    if current.month == 12:
        return f"{current.year + 1:04d}-01-01"
    return f"{current.year:04d}-{current.month + 1:02d}-01"


def _deep_merge(base, override):
    merged = dict(base)
    for key, val in (override or {}).items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], val)
        else:
            merged[key] = val
    return merged


def load_limits(config_path=None, override_path=None):
    """Load default usage limits from loom/usage_limits.yml merged with user overrides."""
    base_path = Path(config_path) if config_path else _DEFAULT_CONFIG_PATH
    base = {}
    if base_path.is_file():
        loaded = yaml.safe_load(base_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            base = loaded

    user_path = Path(override_path) if override_path else default_override_path()
    if user_path.is_file():
        try:
            extra = yaml.safe_load(user_path.read_text(encoding="utf-8"))
            if isinstance(extra, dict):
                base = _deep_merge(base, extra)
        except Exception:
            pass
    return base


def _connect(db_path=None):
    path = Path(db_path) if db_path else default_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript(_SCHEMA)
    return conn


def record_event(
    kind,
    target,
    requests=0,
    prompt_tokens=0,
    completion_tokens=0,
    cost=0.0,
    now=None,
    db_path=None,
):
    """Insert one usage event into SQLite safely across threads."""
    ts = _utc_now(now).isoformat()
    with _DB_LOCK:
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                INSERT INTO usage_events (ts, kind, target, requests, prompt_tokens,
                                          completion_tokens, cost)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    str(kind),
                    str(target),
                    int(requests or 0),
                    int(prompt_tokens or 0),
                    int(completion_tokens or 0),
                    float(cost or 0.0),
                ),
            )
            conn.commit()
        finally:
            conn.close()


def record_model_usage(
    model, prompt_tokens=0, completion_tokens=0, cost=0.0, requests=1, now=None, db_path=None
):
    record_event(
        "model",
        model or "unknown",
        requests=requests,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cost=cost,
        now=now,
        db_path=db_path,
    )


def record_stitch_usage(generations=1, now=None, db_path=None):
    record_event("stitch", "stitch", requests=generations, now=now, db_path=db_path)


def record_deploy_usage(provider, deploys=1, now=None, db_path=None):
    record_event("deploy", provider or "unknown", requests=deploys, now=now, db_path=db_path)


def model_limits_for(model, limits):
    models_cfg = (limits or {}).get("models") or {}
    name = str(model or "")
    for pattern, cfg in models_cfg.items():
        if pattern == "default" or not isinstance(cfg, dict):
            continue
        if fnmatch.fnmatch(name.lower(), pattern.lower()):
            return dict(cfg)
    fallback = models_cfg.get("default")
    return dict(fallback) if isinstance(fallback, dict) else {}


def _pct_and_status(used, limit):
    if not limit or limit <= 0:
        return None, "ok"
    ratio = used / limit
    pct = round(ratio * 100.0, 1)
    if ratio >= LIMIT_THRESHOLD:
        return pct, "limit"
    if ratio >= WARN_THRESHOLD:
        return pct, "warn"
    return pct, "ok"


def _worst_status(*statuses):
    order = {"ok": 0, "warn": 1, "limit": 2}
    return max(statuses, key=lambda s: order.get(s, 0)) if statuses else "ok"


def _query_window(conn, kind, since_ts):
    rows = conn.execute(
        """
        SELECT target,
               SUM(requests),
               SUM(prompt_tokens),
               SUM(completion_tokens),
               SUM(cost)
        FROM usage_events
        WHERE kind = ? AND ts >= ?
        GROUP BY target
        ORDER BY target
        """,
        (kind, since_ts),
    ).fetchall()
    result = {}
    for target, reqs, ptok, ctok, cost in rows:
        result[target] = dict(
            requests=int(reqs or 0),
            prompt_tokens=int(ptok or 0),
            completion_tokens=int(ctok or 0),
            total_tokens=int((ptok or 0) + (ctok or 0)),
            cost=float(cost or 0.0),
        )
    return result


def summarize_usage(now=None, db_path=None, limits=None):
    """Return daily and monthly local usage estimates compared against configured limits."""
    current = _utc_now(now)
    cfg = limits if limits is not None else load_limits()
    day_since = day_start_utc(current)
    month_since = month_start_utc(current)
    path = Path(db_path) if db_path else default_db_path()

    day_models, month_models = {}, {}
    month_stitch, month_deploys = {}, {}
    if path.is_file():
        with _DB_LOCK:
            conn = _connect(path)
            try:
                day_models = _query_window(conn, "model", day_since)
                month_models = _query_window(conn, "model", month_since)
                month_stitch = _query_window(conn, "stitch", month_since)
                month_deploys = _query_window(conn, "deploy", month_since)
            finally:
                conn.close()

    warnings = []
    model_rows = []
    all_models = sorted(set(day_models) | set(month_models))
    for target in all_models:
        day = day_models.get(target, {})
        month = month_models.get(target, {})
        mlim = model_limits_for(target, cfg)
        d_req = day.get("requests", 0)
        m_req = month.get("requests", 0)
        d_tok = day.get("total_tokens", 0)
        m_tok = month.get("total_tokens", 0)
        cost = month.get("cost", 0.0)

        dr_pct, dr_st = _pct_and_status(d_req, mlim.get("daily_requests"))
        mr_pct, mr_st = _pct_and_status(m_req, mlim.get("monthly_requests"))
        dt_pct, dt_st = _pct_and_status(d_tok, mlim.get("daily_tokens"))
        mt_pct, mt_st = _pct_and_status(m_tok, mlim.get("monthly_tokens"))
        status = _worst_status(dr_st, mr_st, dt_st, mt_st)
        pcts = [p for p in (dr_pct, mr_pct, dt_pct, mt_pct) if p is not None]
        peak_pct = max(pcts) if pcts else None

        if dr_st != "ok":
            warnings.append(
                f"{target}: {d_req}/{mlim['daily_requests']} daily requests ({dr_pct:.0f}%)"
            )
        if mr_st != "ok":
            warnings.append(
                f"{target}: {m_req}/{mlim['monthly_requests']} monthly requests ({mr_pct:.0f}%)"
            )
        if dt_st != "ok":
            warnings.append(
                f"{target}: {d_tok:,}/{mlim['daily_tokens']:,} daily tokens ({dt_pct:.0f}%)"
            )
        if mt_st != "ok":
            warnings.append(
                f"{target}: {m_tok:,}/{mlim['monthly_tokens']:,} monthly tokens ({mt_pct:.0f}%)"
            )

        model_rows.append(
            dict(
                target=target,
                day_requests=d_req,
                month_requests=m_req,
                day_tokens=d_tok,
                month_tokens=m_tok,
                cost=round(cost, 6),
                limits=mlim,
                pct=peak_pct,
                status=status,
            )
        )

    stitch_limit = ((cfg.get("stitch") or {}).get("monthly_generations")) if cfg else None
    stitch_used = month_stitch.get("stitch", {}).get("requests", 0)
    s_pct, s_status = _pct_and_status(stitch_used, stitch_limit)
    if s_status != "ok":
        warnings.append(f"Stitch: {stitch_used}/{stitch_limit} monthly generations ({s_pct:.0f}%)")

    deploys_cfg = (cfg.get("deploys") or {}) if cfg else {}
    deploy_rows = []
    all_providers = sorted(set(month_deploys) | set(deploys_cfg))
    for prov in all_providers:
        used = month_deploys.get(prov, {}).get("requests", 0)
        p_cfg = deploys_cfg.get(prov) if isinstance(deploys_cfg.get(prov), dict) else {}
        limit = p_cfg.get("monthly_deploys")
        p_pct, p_status = _pct_and_status(used, limit)
        if p_status != "ok":
            warnings.append(f"Deploy ({prov}): {used}/{limit} monthly deploys ({p_pct:.0f}%)")
        deploy_rows.append(
            dict(target=prov, month_deploys=used, limit=limit, pct=p_pct, status=p_status)
        )

    return dict(
        estimate_label=ESTIMATE_LABEL,
        last_checked=str(cfg.get("last_checked") or "unknown"),
        day_period=current.strftime("%Y-%m-%d"),
        day_resets=next_day_reset(current),
        month_period=current.strftime("%Y-%m"),
        month_resets=next_month_reset(current),
        models=model_rows,
        stitch=dict(
            month_generations=stitch_used,
            limit=stitch_limit,
            pct=s_pct,
            status=s_status,
        ),
        deploys=deploy_rows,
        warnings=warnings,
    )


def check_limit_before(kind, target, delta=1, now=None, db_path=None, limits=None):
    """Check whether adding delta would reach 80% (warn) or pass 100% (limit).

    Returns (level, message) where level is 'ok', 'warn', or 'limit'.
    """
    summary = summarize_usage(now=now, db_path=db_path, limits=limits)
    cfg = limits if limits is not None else load_limits()
    checks = []

    if kind == "model":
        row = next((r for r in summary["models"] if r["target"] == target), None)
        mlim = model_limits_for(target, cfg)
        d_req = (row["day_requests"] if row else 0) + delta
        m_req = (row["month_requests"] if row else 0) + delta
        if mlim.get("daily_requests"):
            checks.append((f"{target} daily requests", d_req, mlim["daily_requests"]))
        if mlim.get("monthly_requests"):
            checks.append((f"{target} monthly requests", m_req, mlim["monthly_requests"]))
    elif kind == "stitch":
        used = summary["stitch"]["month_generations"] + delta
        limit = summary["stitch"]["limit"]
        if limit:
            checks.append(("Stitch monthly generations", used, limit))
    elif kind == "deploy":
        row = next((r for r in summary["deploys"] if r["target"] == target), None)
        used = (row["month_deploys"] if row else 0) + delta
        limit = row["limit"] if row else None
        if limit:
            checks.append((f"{target} monthly deploys", used, limit))

    worst_level = "ok"
    worst_msg = ""
    order = {"ok": 0, "warn": 1, "limit": 2}
    for label, projected, limit in checks:
        ratio = projected / limit
        pct = round(ratio * 100.0)
        if ratio >= LIMIT_THRESHOLD:
            level = "limit"
            msg = f"Local estimate: {label} would reach {projected}/{limit} ({pct}% — over limit)."
        elif ratio >= WARN_THRESHOLD:
            level = "warn"
            msg = f"Local estimate: {label} approaching limit at {projected}/{limit} ({pct}%)."
        else:
            continue
        if order[level] > order[worst_level]:
            worst_level = level
            worst_msg = msg
    return worst_level, worst_msg


def guard_usage(io, kind, target, delta=1, action_label=None, now=None, db_path=None, limits=None):
    """Warn at 80% and ask confirmation before passing 100%. Returns True to proceed."""
    try:
        level, message = check_limit_before(
            kind, target, delta=delta, now=now, db_path=db_path, limits=limits
        )
    except Exception:
        return True
    if level == "ok":
        return True
    io.tool_warning(message)
    if level == "limit":
        what = action_label or f"{kind} ({target})"
        return bool(io.confirm_ask(f"Proceed with {what} anyway?", default="n"))
    return True


def _bar(pct, width=10):
    if pct is None:
        return ""
    filled = max(0, min(width, round((pct / 100.0) * width)))
    return "[" + "#" * filled + "-" * (width - filled) + f"] {pct:.0f}%"


def format_usage_report(summary, session_sections=None):
    """Format usage summary as readable plain text (inspired by /cost on terminal-ui)."""
    lines = [
        f"Usage ({summary['estimate_label']})",
        (
            f"Limits last checked: {summary['last_checked']}  |  "
            f"Daily resets {summary['day_resets']}  |  "
            f"Monthly resets {summary['month_resets']}"
        ),
    ]
    if session_sections:
        for title, rows in session_sections:
            lines.append("")
            lines.append(f"{title}:")
            for label, value in rows:
                lines.append(f"  {label}: {value}")

    lines.append("")
    lines.append(f"Models (today {summary['day_period']} / month {summary['month_period']}):")
    if not summary["models"]:
        lines.append("  No model usage recorded yet.")
    else:
        for row in summary["models"]:
            bar = f"  {_bar(row['pct'])}" if row["pct"] is not None else ""
            lim = row.get("limits") or {}
            d_lim = f"/{lim['daily_requests']}" if lim.get("daily_requests") else ""
            lines.append(
                f"  {row['target']}: {row['day_requests']}{d_lim} req today,"
                f" {row['month_requests']} req month, {row['month_tokens']:,} tokens month"
                f"{bar}"
            )

    st = summary["stitch"]
    st_lim = f"/{st['limit']}" if st.get("limit") else ""
    st_bar = f"  {_bar(st['pct'])}" if st.get("pct") is not None else ""
    lines.append("")
    lines.append(f"Stitch: {st['month_generations']}{st_lim} generations this month{st_bar}")

    lines.append("")
    lines.append("Deploys (this month):")
    for row in summary["deploys"]:
        lim = f"/{row['limit']}" if row.get("limit") else ""
        bar = f"  {_bar(row['pct'])}" if row.get("pct") is not None else ""
        lines.append(f"  {row['target']}: {row['month_deploys']}{lim} deploys{bar}")

    if summary["warnings"]:
        lines.append("")
        lines.append("Warnings:")
        for warn in summary["warnings"]:
            lines.append(f"  ! {warn}")
    return "\n".join(lines)

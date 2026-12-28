"""
Tech stack recommendation for /project (between Planning and Design).

Flow:
1. Read the catalog from loom/stacks.yml (every entry validated for required fields and
   an existing template, or null).
2. Gather five answers (app type, expected users, languages, persistence, priority),
   skipping any question the PRD already answers clearly.
3. Filter in code first: drop stacks that need a credit card or break a stated
   requirement.
4. Ask the model to rank and explain the surviving options (2-3) as JSON. Malformed JSON
   is retried once with a corrective prompt, then fails with a readable error.
5. Present the comparison (StackCard in the web UI, numbered choices in the terminal),
   including an "other" option that warns there is no tested template or deploy path.
6. Write the decision to loom-project/2a-tech-stack.md and record it in project memory.
"""

import json
import re
from pathlib import Path

import yaml

from loom.phases import DOCS_DIR, STACK_DOC
from loom.project_templates import find_templates

CATALOG_FILE = Path(__file__).resolve().parent / "stacks.yml"
OTHER_STACK = "other"
MAX_OPTIONS = 3
MAX_MODEL_RETRIES = 1

REQUIRED_FIELDS = (
    "name",
    "template",
    "app_type",
    "language",
    "pros",
    "cons",
    "hosting_target",
    "free_limits",
    "card_needed",
    "last_checked",
)

APP_TYPES = ("web-static", "web-fullstack", "cli", "ml-pipeline")
PRIORITIES = ("speed", "learning", "scale")
EXPECTED_USERS = ("personal", "small-team", "public")

QUESTIONS = (
    (
        "app_type",
        "What kind of app is this?",
        ["(s)tatic web", "(f)ullstack web", "(c)li", "(m)l pipeline"],
        {
            "static web": "web-static",
            "fullstack web": "web-fullstack",
            "cli": "cli",
            "ml pipeline": "ml-pipeline",
        },
    ),
    (
        "expected_users",
        "Who are the expected users?",
        ["(p)ersonal", "(t)eam", "p(u)blic"],
        {
            "personal": "personal",
            "team": "small-team",
            "public": "public",
        },
    ),
    (
        "languages",
        "Which languages do you know or prefer?",
        ["(p)ython", "(t)ypescript", "(b)oth", "(a)ny"],
        {
            "python": "python",
            "typescript": "typescript",
            "both": "both",
            "any": "any",
        },
    ),
    (
        "persistence",
        "Must data persist on a server/database?",
        ["(y)es", "(n)o"],
        {
            "yes": "yes",
            "no": "no",
        },
    ),
    (
        "priority",
        "What matters most for this build?",
        ["(s)peed", "(l)earning", "s(c)ale"],
        {
            "speed": "speed",
            "learning": "learning",
            "scale": "scale",
        },
    ),
)

OTHER_WARNING = "Warning: 'other' has no tested Loom template or automated free-tier deploy path."

SYSTEM_PROMPT = (
    "You are a pragmatic software architect helping a single developer choose the BEST free-tier"
    " tech stack for their specific project.\nYou are NOT restricted to the Loom preset catalog."
    " Recommend 2-3 genuinely distinct, free-tier stacks that best fit this exact project idea,"
    " PRD, and requirements (mixing Loom presets when they fit well with other popular stacks when"
    " they fit better — e.g. Go + HTMX, SvelteKit, Next.js, Flutter, Chrome Extension,"
    " etc.).\nAvoid paid services or stacks that require a credit card (set card_needed: true if a"
    " card is required so code can drop it).\nReturn ONLY valid JSON (no prose outside JSON)"
    ' matching this shape:\n{\n  "recommendation": "<stack-slug>",\n  "reason": "<one concise'
    ' sentence explaining why>",\n  "options": [\n    {\n      "name": "<lowercase-slug, e.g.'
    ' static-react or go-htmx>",\n      "language": "<e.g. typescript, python, go,'
    ' python+typescript>",\n      "app_type":'
    ' "<web-static|web-fullstack|cli|ml-pipeline|mobile|desktop|extension|other>",\n     '
    ' "hosting_target": "<free host or local>",\n      "hosting_limits": "<free-tier limits>",\n   '
    '   "card_needed": false,\n      "pros": ["..."],\n      "cons": ["..."],\n      "best_fit":'
    ' "<short description>",\n      "score": 1\n    }\n  ]\n}'
)


class StackAdvisorError(Exception):
    pass


# --- Catalog ---


def load_catalog(path=None, root=None):
    """Load and validate the tech stack catalog from loom/stacks.yml."""
    catalog_path = Path(path) if path else CATALOG_FILE
    try:
        raw = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as err:
        raise StackAdvisorError(f"Unable to read stack catalog {catalog_path}: {err}")
    if not isinstance(raw, dict) or not isinstance(raw.get("stacks"), list):
        raise StackAdvisorError(f"{catalog_path} must define a 'stacks' list")
    entries = raw["stacks"]
    validate_catalog(entries, root=root)
    return entries


def validate_catalog(entries, root=None):
    """Validate that every entry has required fields and a valid template (or None)."""
    templates = find_templates(root or Path.cwd())
    seen = set()
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise StackAdvisorError(f"Stack entry #{i + 1} must be a mapping")
        missing = [field for field in REQUIRED_FIELDS if field not in entry]
        if missing:
            label = entry.get("name") or f"#{i + 1}"
            raise StackAdvisorError(f"Stack {label!r} is missing fields: {', '.join(missing)}")
        name = entry["name"]
        if not isinstance(name, str) or not name.strip():
            raise StackAdvisorError(f"Stack entry #{i + 1} has an invalid name")
        if name in seen:
            raise StackAdvisorError(f"Duplicate stack name {name!r} in catalog")
        seen.add(name)
        template = entry["template"]
        if template is not None and template not in templates:
            raise StackAdvisorError(f"Stack {name!r} references missing template {template!r}")
        if not isinstance(entry["card_needed"], bool):
            raise StackAdvisorError(f"Stack {name!r}: card_needed must be true or false")
        if not isinstance(entry["pros"], list) or not isinstance(entry["cons"], list):
            raise StackAdvisorError(f"Stack {name!r}: pros and cons must be lists")
    return True


def get_stack(name, catalog=None, root=None):
    """Return the catalog entry matching name, or None."""
    entries = catalog if catalog is not None else load_catalog(root=root)
    for entry in entries:
        if entry["name"] == name:
            return entry
    return None


# --- PRD Extraction & Requirements ---


def extract_from_prd(text):
    """Infer answers already stated in the PRD so we skip redundant questions."""
    if not text:
        return {}
    lower = text.lower()
    found = {}

    # App type (check explicit static / no-backend phrases before generic "backend"/"database")
    if re.search(
        r"\b(ml pipeline|machine learning|scikit-learn|train(?:ing)? (?:a )?model|"
        r"feature engineering|dataset)\b",
        lower,
    ):
        found["app_type"] = "ml-pipeline"
    elif re.search(r"\b(command[- ]line|cli tool|argparse|terminal utility|subcommand)\b", lower):
        found["app_type"] = "cli"
    elif re.search(
        r"\b(static site|landing page|portfolio|no backend|no database|"
        r"localstorage only|client[- ]side only)\b",
        lower,
    ):
        found["app_type"] = "web-static"
    elif re.search(
        r"\b(rest api|backend|fastapi|server[- ]side|database|sqlite|postgres|"
        r"authentication|login|multi[- ]user)\b",
        lower,
    ):
        found["app_type"] = "web-fullstack"
    elif re.search(
        r"\b(single[- ]page app|client[- ]side|to[- ]?do (?:list|app|site)|localstorage)\b",
        lower,
    ):
        found["app_type"] = "web-static"

    # Expected users
    if re.search(r"\b(public users|anyone on the internet|thousands of users)\b", lower):
        found["expected_users"] = "public"
    elif re.search(r"\b(small team|internal team|shared by team)\b", lower):
        found["expected_users"] = "small-team"
    elif re.search(r"\b(single[- ]user|personal use|just for me|solo user)\b", lower):
        found["expected_users"] = "personal"

    # Languages
    mentions_py = bool(re.search(r"\b(python|fastapi|pytest|scikit-learn)\b", lower))
    mentions_ts = bool(re.search(r"\b(typescript|react|vite|javascript)\b", lower))
    if mentions_py and mentions_ts:
        found["languages"] = "both"
    elif mentions_py:
        found["languages"] = "python"
    elif mentions_ts:
        found["languages"] = "typescript"

    # Persistence
    if re.search(
        r"\b(no database|no backend|in[- ]memory only|localstorage only|"
        r"without persistence|no server[- ]side storage)\b",
        lower,
    ):
        found["persistence"] = "no"
    elif re.search(
        r"\b(database|postgres|sqlite|server[- ]side storage|persist(?:s|ent|ence)?|"
        r"save accounts|multi[- ]user data)\b",
        lower,
    ):
        found["persistence"] = "yes"

    # Priority
    if re.search(r"\b(mvp|ship quickly|fast prototype|as fast as possible|speed)\b", lower):
        found["priority"] = "speed"
    elif re.search(r"\b(learn(?:ing)?|educational|study project)\b", lower):
        found["priority"] = "learning"
    elif re.search(r"\b(scalab|high traffic|production scale)\b", lower):
        found["priority"] = "scale"

    return found


def gather_requirements(io, prd_text=""):
    """Ask the five stack questions, skipping any the PRD already answers."""
    reqs = extract_from_prd(prd_text)
    if reqs:
        summary = ", ".join(f"{k}={v}" for k, v in reqs.items())
        io.tool_output(f"From the PRD: {summary}")
    for key, question, choices, mapping in QUESTIONS:
        if key in reqs:
            continue
        answer = io.choice_ask(question, choices, default=choices[0])
        reqs[key] = mapping.get(answer, answer)
    return reqs


# --- Deterministic Code-First Filtering ---


def filter_stacks(catalog, requirements, allow_card=False):
    """Drop stacks that break a stated requirement before invoking the model.

    Returns (candidates, dropped) where dropped is a list of {name, reason}.
    """
    app_type = (requirements.get("app_type") or "").strip().lower()
    persistence = (requirements.get("persistence") or "").strip().lower()
    language = (requirements.get("languages") or "any").strip().lower()
    users = (requirements.get("expected_users") or "").strip().lower()

    candidates = []
    dropped = []

    for entry in catalog:
        name = entry["name"]
        reason = None

        if entry.get("card_needed") and not allow_card:
            reason = "requires a credit card"
        if not reason and app_type and entry.get("app_type") != app_type:
            # Allow web-fullstack as a secondary option when web-static is requested
            if not (app_type == "web-static" and entry.get("app_type") == "web-fullstack"):
                reason = f"app type is {entry.get('app_type')}, not {app_type}"
        if not reason and persistence == "yes" and not entry.get("supports_persistence", False):
            reason = "no server-side persistence or database"
        if not reason and users == "public" and entry.get("app_type") == "cli":
            reason = "local CLI is not suited for public web users"
        if not reason and language not in ("", "any", "both"):
            entry_langs = set(entry.get("language", "").lower().split("+"))
            if not entry_langs.issubset({language}):
                reason = f"uses {entry.get('language')}, not only {language}"

        if reason:
            dropped.append(dict(name=name, reason=reason))
        else:
            candidates.append(entry)

    return candidates, dropped


def widen_candidates(catalog, candidates, dropped, requirements, min_count=2, allow_card=False):
    """When strict filtering yields fewer than min_count options, include compatible
    free alternatives (never violating card, server-persistence, or public-CLI rules)
    so the developer can compare 2-3 stacks."""
    if len(candidates) >= min_count:
        return candidates, dropped

    app_type = (requirements.get("app_type") or "").strip().lower()
    persistence = (requirements.get("persistence") or "").strip().lower()
    users = (requirements.get("expected_users") or "").strip().lower()
    have = {entry["name"] for entry in candidates}

    # First pass: same app type (or fullstack upgrade for static web) ignoring strict language
    # Second pass: python-cli for ml-pipeline as a simpler local alternative
    for entry in catalog:
        if len(candidates) >= MAX_OPTIONS:
            break
        name = entry["name"]
        if name in have:
            continue
        if entry.get("card_needed") and not allow_card:
            continue
        if persistence == "yes" and not entry.get("supports_persistence", False):
            continue
        if users == "public" and entry.get("app_type") == "cli":
            continue
        compatible = (
            not app_type
            or entry.get("app_type") == app_type
            or (app_type == "web-static" and entry.get("app_type") == "web-fullstack")
            or (app_type == "ml-pipeline" and entry.get("app_type") == "cli")
        )
        if compatible:
            candidates.append(entry)
            have.add(name)

    remaining_dropped = [item for item in dropped if item["name"] not in have]
    return candidates, remaining_dropped


# --- Model Ranking & Validation ---


def build_ranking_prompt(idea, prd_text, candidates, requirements):
    catalog_summary = []
    for entry in candidates:
        catalog_summary.append(
            dict(
                name=entry["name"],
                template=entry["template"],
                app_type=entry["app_type"],
                language=entry["language"],
                pros=entry["pros"],
                cons=entry["cons"],
                best_for=entry.get("best_for", []),
                hosting_target=entry["hosting_target"],
                free_limits=entry["free_limits"],
                card_needed=entry["card_needed"],
                last_checked=entry["last_checked"],
            )
        )
    parts = [
        f"Project idea: {idea}",
        f"Requirements: {json.dumps(requirements)}",
        (
            "Tested Loom presets (reference — use when they fit well, and feel free to"
            " propose better-fitting stacks outside this list): "
            f"{json.dumps(catalog_summary, indent=2)}"
        ),
    ]
    if prd_text:
        parts.append(f"PRD excerpt:\n{prd_text[:4000]}")
    parts.append(
        f"Recommend 2-{MAX_OPTIONS} best-fit free-tier stacks for this specific project."
        " Explain pros, cons, best_fit, hosting_target, hosting_limits, language, and"
        " card_needed for each, and pick one recommendation. Do NOT invent a Loom template;"
        " Loom attaches templates automatically when a name matches a preset."
    )
    return "\n\n".join(parts)


def extract_json_object(text):
    """Extract a JSON object from raw model output (stripping optional code fences)."""
    if not text or not isinstance(text, str):
        raise ValueError("empty response")
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("no JSON object found")
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def normalize_slug(name):
    """Normalize a model-proposed stack name into a clean lowercase slug."""
    if not isinstance(name, str):
        return ""
    return re.sub(r"[^a-z0-9._+-]+", "-", name.strip().lower()).strip("-")


def validate_ranking(data, candidates, allow_custom=True, allow_card=False):
    """Validate and normalize the model's ranking JSON.

    When allow_custom is True (default), the model may propose any free-tier stack slug
    for the project; preset entries from candidates keep their verified template, hosting
    metadata, and last_checked date, while custom proposals are clearly marked
    tested=False with template=None. Stacks requiring a credit card are dropped unless
    allow_card is True.
    """
    if not isinstance(data, dict):
        raise ValueError("response must be a JSON object")
    by_name = {entry["name"]: entry for entry in candidates}
    recommendation = normalize_slug(data.get("recommendation"))
    reason = data.get("reason")
    options = data.get("options")

    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("'reason' must be a non-empty string")
    if not isinstance(options, list) or not options:
        raise ValueError("'options' must be a non-empty list")
    if not recommendation:
        raise ValueError("'recommendation' must be a non-empty stack name")
    if not allow_custom and recommendation not in by_name:
        raise ValueError(
            f"'recommendation' must be one of the candidate names: {', '.join(by_name)}"
        )

    normalized = []
    seen = set()
    for item in options:
        if not isinstance(item, dict):
            raise ValueError("each option must be an object")
        name = normalize_slug(item.get("name"))
        if not name or name in seen:
            raise ValueError(f"option name {item.get('name')!r} is invalid or duplicated")
        if not allow_custom and name not in by_name:
            raise ValueError(f"option name {name!r} is invalid or duplicated")

        entry = by_name.get(name)
        card_needed = bool(
            entry["card_needed"] if entry is not None else item.get("card_needed", False)
        )
        if card_needed and not allow_card:
            # Hard free-tier rule: never recommend stacks requiring a credit card
            continue

        seen.add(name)
        pros = item.get("pros")
        cons = item.get("cons")
        if not isinstance(pros, list) or not all(isinstance(p, str) for p in pros):
            raise ValueError(f"option {name!r}: 'pros' must be a list of strings")
        if not isinstance(cons, list) or not all(isinstance(c, str) for c in cons):
            raise ValueError(f"option {name!r}: 'cons' must be a list of strings")

        if entry is not None:
            tested = bool(entry.get("template"))
            template = entry["template"]
            language = entry["language"]
            app_type = entry["app_type"]
            hosting_target = entry["hosting_target"]
            hosting_limits = item.get("hosting_limits") or entry["free_limits"]
            last_checked = entry["last_checked"]
            best_fit = item.get("best_fit") or "; ".join(entry.get("best_for", []))
            pros_out = pros or list(entry["pros"])
            cons_out = cons or list(entry["cons"])
        else:
            tested = False
            template = None
            language = str(item.get("language") or "mixed").strip()
            app_type = str(item.get("app_type") or "other").strip()
            hosting_target = str(item.get("hosting_target") or "Local / free-tier host").strip()
            hosting_limits = str(
                item.get("hosting_limits") or "Verify current free-tier limits before deploying"
            ).strip()
            last_checked = "unverified"
            best_fit = str(item.get("best_fit") or "Tailored for this project").strip()
            pros_out = pros
            cons_out = list(cons)
            if not any("template" in c.lower() for c in cons_out):
                cons_out.append(
                    "No pre-tested Loom template — Design and Building scaffold it from scratch"
                )

        normalized.append(
            dict(
                name=name,
                template=template,
                tested=tested,
                language=language,
                app_type=app_type,
                hosting_target=hosting_target,
                hosting_limits=str(hosting_limits),
                card_needed=card_needed,
                last_checked=last_checked,
                pros=pros_out,
                cons=cons_out,
                best_fit=str(best_fit),
                recommended=(name == recommendation),
            )
        )

    if not normalized:
        raise ValueError("all returned options require a credit card or were invalid")
    if recommendation not in seen:
        if allow_custom:
            recommendation = normalized[0]["name"]
            normalized[0]["recommended"] = True
        else:
            raise ValueError("recommended stack is missing from 'options'")

    normalized.sort(key=lambda o: (not o["recommended"],))
    return dict(
        recommendation=recommendation,
        reason=reason.strip(),
        options=normalized[:MAX_OPTIONS],
    )


def default_model_call(coder, messages):
    """Call the coder's main model through LiteLLM and return its reply text."""
    from loom.llm import litellm

    kwargs = dict(model=coder.main_model.name, messages=messages, stream=False)
    if coder.main_model.extra_params:
        kwargs.update(coder.main_model.extra_params)
    response = litellm.completion(**kwargs)
    return response.choices[0].message.content or ""


def rank_with_model(
    coder, idea, prd_text, candidates, requirements, call_model=None, allow_custom=True
):
    """Ask the model to recommend and explain 2-3 best-fit stacks (presets or open custom
    stacks). Retries once on malformed output."""
    if not candidates and not allow_custom:
        raise StackAdvisorError("No stacks match those requirements; choose 'other' or adjust.")

    invoke = call_model or (lambda messages: default_model_call(coder, messages))
    prompt = build_ranking_prompt(idea, prd_text, candidates, requirements)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]

    last_error = None
    for attempt in range(MAX_MODEL_RETRIES + 1):
        try:
            raw = invoke(messages)
            parsed = extract_json_object(raw)
            return validate_ranking(parsed, candidates, allow_custom=allow_custom)
        except Exception as err:
            last_error = err
            if attempt < MAX_MODEL_RETRIES:
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your previous output was invalid ({err}). "
                            "Reply ONLY with valid JSON matching the requested schema."
                        ),
                    }
                )
    raise StackAdvisorError(
        "Could not parse a valid tech stack recommendation after "
        f"{MAX_MODEL_RETRIES + 1} attempts: {last_error}"
    )


def fallback_ranking(candidates, requirements):
    """Deterministic fallback ranking when no model call is requested."""
    if not candidates:
        return dict(recommendation=OTHER_STACK, reason="No catalog stack matched.", options=[])
    priority = requirements.get("priority") or "speed"
    app_type = requirements.get("app_type") or ""

    def score(entry):
        return (
            entry.get("app_type") == app_type,
            priority in entry.get("priority_fit", []),
            not entry.get("card_needed", False),
        )

    ranked = sorted(candidates, key=score, reverse=True)[:MAX_OPTIONS]
    top = ranked[0]
    options = [
        dict(
            name=e["name"],
            template=e["template"],
            tested=bool(e.get("template")),
            language=e["language"],
            app_type=e["app_type"],
            hosting_target=e["hosting_target"],
            hosting_limits=e["free_limits"],
            card_needed=e["card_needed"],
            last_checked=e["last_checked"],
            pros=list(e["pros"]),
            cons=list(e["cons"]),
            best_fit="; ".join(e.get("best_for", [])),
            recommended=(e["name"] == top["name"]),
        )
        for e in ranked
    ]
    return dict(
        recommendation=top["name"],
        reason=f"Best match for {app_type or 'this project'} prioritizing {priority}.",
        options=options,
    )


# --- Presentation ---


def format_comparison(ranking, dropped=None):
    """Readable terminal comparison of recommended stacks and dropped options."""
    lines = []
    rec = ranking["recommendation"]
    lines.append(f"Recommended stack: {rec} — {ranking['reason']}")
    lines.append("")
    for idx, opt in enumerate(ranking["options"], start=1):
        badge = " (recommended)" if opt["recommended"] else ""
        lines.append(f"{idx}. {opt['name']}{badge}")
        lines.append(f"   Template: {opt['template'] or 'none'} · Language: {opt['language']}")
        lines.append(f"   Best fit: {opt['best_fit']}")
        lines.append(f"   Hosting:  {opt['hosting_target']} — {opt['hosting_limits']}")
        lines.append(
            f"   Card:     {'yes' if opt['card_needed'] else 'no'} · Checked: {opt['last_checked']}"
        )
        lines.append("   Pros:     " + "; ".join(opt["pros"]))
        lines.append("   Cons:     " + "; ".join(opt["cons"]))
        lines.append("")
    lines.append("o. other — custom stack (no tested template or deploy path)")
    if dropped:
        lines.append("")
        lines.append("Filtered out before ranking:")
        for item in dropped:
            lines.append(f"  - {item['name']}: {item['reason']}")
    return "\n".join(lines)


def ask_stack_choice(io, ranking, dropped=None):
    """Ask the founder to select a stack (comparison card in web UI, numbered in CLI)."""
    options = ranking["options"]
    io.tool_output(format_comparison(ranking, dropped))

    choices = [f"({i}) {opt['name']}" for i, opt in enumerate(options, start=1)]
    choices.append("other")
    default = choices[0]

    payload = dict(
        recommendation=ranking["recommendation"],
        reason=ranking["reason"],
        options=options,
        dropped=dropped or [],
        warning=OTHER_WARNING,
    )
    answer = io.choice_ask(
        "Which tech stack should Design and Building use?",
        choices,
        default=default,
        stack=payload,
    )
    normalized = (answer or "").strip().lower()
    if normalized.startswith("other") or normalized == "o":
        return OTHER_STACK
    for i, opt in enumerate(options, start=1):
        if normalized in (f"{i} {opt['name']}".lower(), str(i), opt["name"].lower()):
            return opt["name"]
    return ranking["recommendation"]


# --- Document I/O ---


def render_stack_doc(
    selected, template_name, ranking, requirements, dropped=None, note="", tested=None
):
    """Render loom-project/2a-tech-stack.md."""
    if tested is None:
        tested = bool(template_name)
    lines = [
        "# Tech Stack Decision",
        "",
        f"**Selected stack:** `{selected}`",
        f"**Template:** `{template_name or 'none'}`",
        f"**Tested preset:** {'yes' if tested else 'no'}",
        f"**Recommended:** `{ranking['recommendation']}` — {ranking['reason']}",
        "",
    ]
    if selected == OTHER_STACK or not tested:
        lines.extend([f"> {OTHER_WARNING}", ""])
        if note:
            lines.extend([f"**Custom stack:** {note}", ""])
    if requirements:
        lines.append("## Requirements")
        lines.append("")
        for key, value in requirements.items():
            lines.append(f"- **{key.replace('_', ' ').title()}:** {value}")
        lines.append("")
    if ranking.get("options"):
        lines.append("## Options Compared")
        lines.append("")
        for opt in ranking["options"]:
            tag = " *(recommended)*" if opt["recommended"] else ""
            chosen = " *(selected)*" if opt["name"] == selected else ""
            lines.extend(
                [
                    f"### {opt['name']}{tag}{chosen}",
                    "",
                    f"- **Template:** `{opt['template'] or 'none'}`",
                    f"- **Language:** {opt['language']}",
                    f"- **Best fit:** {opt['best_fit']}",
                    f"- **Hosting:** {opt['hosting_target']}",
                    f"- **Free limits:** {opt['hosting_limits']}",
                    f"- **Card needed:** {'yes' if opt['card_needed'] else 'no'}",
                    f"- **Last checked:** {opt['last_checked']}",
                    "- **Pros:** " + "; ".join(opt["pros"]),
                    "- **Cons:** " + "; ".join(opt["cons"]),
                    "",
                ]
            )
    if dropped:
        lines.append("## Filtered Out")
        lines.append("")
        for item in dropped:
            lines.append(f"- **{item['name']}:** {item['reason']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def read_stack_choice(text):
    """Parse (selected_stack, template_name_or_None) from loom-project/2a-tech-stack.md."""
    if not text:
        return None, None
    stack_match = re.search(
        r"^\*\*Selected stack:\*\*\s*`?([^`\n]+)`?", text, re.IGNORECASE | re.MULTILINE
    )
    tmpl_match = re.search(
        r"^\*\*Template:\*\*\s*`?([^`\n]+)`?", text, re.IGNORECASE | re.MULTILINE
    )
    selected = stack_match.group(1).strip() if stack_match else None
    template = tmpl_match.group(1).strip() if tmpl_match else None
    if template and template.lower() in ("none", "n/a", "-"):
        template = None
    return selected, template


def write_stack_doc(root, content):
    """Write loom-project/2a-tech-stack.md inside root and return its Path."""
    path = Path(root) / STACK_DOC
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def stack_doc_path(root):
    return Path(root) / STACK_DOC


def ensure_docs_dir():
    return DOCS_DIR

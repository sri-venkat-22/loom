"""
Phase 3 design choice for /project: generates 2-3 variants of the main screen (via
Google Stitch when connected, or self-contained HTML mockups as a fallback), lets the
developer compare and pick one (with one round of "change this"), generates the secondary
screens in the same style, and writes loom-project/DESIGN.md for Building to follow.

Skipped automatically for CLI and ML pipeline projects.
"""

import json
import re
from pathlib import Path

import httpx

from loom import stitch
from loom.phases import DESIGN_DOC, DESIGNS_DIR

DEFAULT_VARIANTS = 2
MAX_VARIANTS = 3
MAX_HTML_BYTES = 500_000
MAX_SCREENSHOT_BYTES = 5_000_000
MAX_MODEL_RETRIES = 1
DESIGN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,48}$")

SKIP_STACKS = frozenset({"python-cli", "node-cli", "ml-pipeline"})
SKIP_APP_TYPES = frozenset({"cli", "ml-pipeline"})

FALLBACK_SYSTEM_PROMPT = (
    "You are a UI/UX designer creating ONE self-contained HTML+CSS mockup of a web app's"
    " main screen so a developer can compare visual directions.\n"
    "Output ONLY raw HTML (no JSON, no explanation outside HTML). Start with these three"
    " comment lines, then a complete <!doctype html> document:\n"
    "<!-- TITLE: Short Name -->\n"
    "<!-- STYLE: One-line visual style summary -->\n"
    "<!-- NOTES: Key layout, colors, and typography choices -->\n"
    "<!doctype html>\n"
    '<html lang="en">...</html>\n'
    "Rules: inline <style> CSS only, compact (~60-120 lines), responsive, NO <script>"
    " tags, NO external CDN scripts or fonts required to look good."
)

SECONDARY_SYSTEM_PROMPT = (
    "You are a UI/UX designer extending a chosen design into the remaining screens and a"
    " concise DESIGN.md specification.\n"
    "Match the exact colors, typography, spacing, and components of the chosen main screen."
    " Return ONLY valid JSON (no prose outside JSON) matching this shape:\n"
    "{\n"
    '  "design_md": "# Design Specification\\n...",\n'
    '  "screens": [\n'
    "    {\n"
    '      "id": "<lowercase-slug>",\n'
    '      "title": "<screen title>",\n'
    '      "notes": "<what this screen does>",\n'
    '      "html": "<!doctype html>..."\n'
    "    }\n"
    "  ]\n"
    "}"
)

CHANGE_CHOICE = "change this"


class DesignChoiceError(Exception):
    pass


class StitchFallbackNeeded(Exception):
    """Raised when Stitch is missing, times out, fails auth, or hits quota."""


# --- Skip logic & safe paths ---


def should_skip(state, stack_doc=""):
    """Whether Phase 3 design choice should be skipped (CLI and ML pipeline projects)."""
    if not state:
        return False
    stack = state.data.get("stack") or {}
    name = (stack.get("name") or "").strip().lower()
    template = (stack.get("template") or "").strip().lower()
    if name in SKIP_STACKS or template in SKIP_STACKS:
        return True
    if stack_doc:
        match = re.search(
            r"^\s*-\s*\*\*App Type:\*\*\s*([^\n]+)$", stack_doc, re.IGNORECASE | re.MULTILINE
        )
        if match and match.group(1).strip().lower() in SKIP_APP_TYPES:
            return True
    return False


def clamp_variants(count):
    """Clamp variant count to [1, MAX_VARIANTS], defaulting to DEFAULT_VARIANTS."""
    if count is None:
        return DEFAULT_VARIANTS
    try:
        num = int(count)
    except (TypeError, ValueError):
        return DEFAULT_VARIANTS
    return max(1, min(MAX_VARIANTS, num))


def safe_design_id(design_id):
    """Validate design_id so it can never escape loom-project/designs/."""
    if not isinstance(design_id, str):
        raise DesignChoiceError("Design id must be a string.")
    cleaned = design_id.strip().lower()
    if (
        not cleaned
        or ".." in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or "\x00" in cleaned
        or not DESIGN_ID_RE.match(cleaned)
    ):
        raise DesignChoiceError(f"Unsafe or invalid design id: {design_id!r}")
    return cleaned


def designs_root(root):
    return Path(root) / DESIGNS_DIR


def design_dir(root, design_id):
    """Return validated folder path loom-project/designs/<id>, preventing traversal."""
    slug = safe_design_id(design_id)
    base = designs_root(root).resolve()
    target = (base / slug).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        raise DesignChoiceError(f"Design id {design_id!r} escapes {DESIGNS_DIR}/")
    return target


# --- Brief extraction ---


def extract_screens(prd_text):
    """Pull up to 4 screen names from the PRD, or sensible defaults."""
    defaults = ["Main screen", "Detail view", "Settings"]
    if not prd_text:
        return defaults
    found = []
    for match in re.finditer(
        r"^\s*[-*]\s*\*{0,2}([A-Z][A-Za-z0-9 &/()-]{2,40}?"
        r"(?:\s+(?:page|screen|view|dashboard|list|modal|settings|editor|home)))\*{0,2}",
        prd_text,
        re.IGNORECASE | re.MULTILINE,
    ):
        name = " ".join(match.group(1).split())
        if name.lower() not in {item.lower() for item in found}:
            found.append(name)
        if len(found) >= 4:
            break
    return found or defaults


def build_design_brief(idea, prd_text="", stack_text=""):
    """Build one concise design brief from the PRD and selected stack."""
    screens = extract_screens(prd_text)
    main_screen = screens[0]
    other_screens = screens[1:] or ["Detail view", "Settings"]
    lower = f"{idea}\n{prd_text}".lower()

    if any(word in lower for word in ("mobile", "phone", "ios", "android")):
        devices = "Mobile-first (390px) with responsive desktop layout"
    elif any(word in lower for word in ("extension", "popup", "browser")):
        devices = "Compact extension popup (380px) plus clean options view"
    else:
        devices = "Desktop (1280px) and mobile (390px) responsive"

    if any(word in lower for word in ("playful", "fun", "game", "kids")):
        tone = "Playful, friendly, high-clarity"
    elif any(word in lower for word in ("finance", "enterprise", "medical", "legal")):
        tone = "Calm, trustworthy, crisp editorial"
    else:
        tone = "Clean, modern, focused single-user productivity"

    colors = "One clear accent color, high-contrast text, neutral surfaces (light & dark friendly)"

    return dict(
        idea=idea.strip(),
        main_screen=main_screen,
        secondary_screens=other_screens,
        devices=devices,
        tone=tone,
        colors=colors,
    )


def format_brief(brief):
    return (
        f"Main screen: {brief['main_screen']}\n"
        f"Other screens: {', '.join(brief['secondary_screens'])}\n"
        f"Devices: {brief['devices']}\n"
        f"Tone: {brief['tone']}\n"
        f"Colors: {brief['colors']}"
    )


# --- Saving & loading variants ---


def save_variant(root, variant, source):
    """Save one variant's HTML, optional screenshot, notes, and metadata."""
    slug = safe_design_id(variant["id"])
    folder = design_dir(root, slug)
    folder.mkdir(parents=True, exist_ok=True)

    html = (variant.get("html") or "").replace("\r\n", "\n")
    if len(html.encode("utf-8")) > MAX_HTML_BYTES:
        raise DesignChoiceError(f"Design {slug!r} HTML exceeds {MAX_HTML_BYTES:,} bytes.")

    html_path = folder / "index.html"
    html_path.write_text(html, encoding="utf-8")

    notes_text = (
        f"# {variant.get('title') or slug}\n\n"
        f"**Style:** {variant.get('style') or 'Custom'}\n"
        f"**Source:** {source}\n\n"
        f"{variant.get('notes') or ''}\n"
    )
    notes_path = folder / "notes.md"
    notes_path.write_text(notes_text, encoding="utf-8")

    screenshot_rel = None
    screenshot_bytes = variant.get("screenshot_bytes")
    if screenshot_bytes and len(screenshot_bytes) <= MAX_SCREENSHOT_BYTES:
        shot_path = folder / "screenshot.png"
        shot_path.write_bytes(screenshot_bytes)
        screenshot_rel = f"{DESIGNS_DIR}/{slug}/screenshot.png"

    meta = dict(
        id=slug,
        title=str(variant.get("title") or slug),
        style=str(variant.get("style") or ""),
        notes=str(variant.get("notes") or ""),
        source=source,
        html_path=f"{DESIGNS_DIR}/{slug}/index.html",
        notes_path=f"{DESIGNS_DIR}/{slug}/notes.md",
        screenshot_path=screenshot_rel,
        project_id=variant.get("project_id"),
        screen_id=variant.get("screen_id"),
    )
    (folder / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return dict(meta, html=html)


def load_saved_variants(root):
    """Load saved design variants from loom-project/designs/, sorted by id."""
    base = designs_root(root)
    if not base.is_dir():
        return []
    found = []
    for entry in sorted(base.iterdir()):
        if not entry.is_dir() or entry.is_symlink():
            continue
        meta_path = entry / "meta.json"
        html_path = entry / "index.html"
        if not meta_path.is_file() or not html_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            slug = safe_design_id(meta.get("id") or entry.name)
            html = html_path.read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError, DesignChoiceError):
            continue
        meta["id"] = slug
        meta["html"] = html
        found.append(meta)
    return found


def clear_saved_variants(root):
    """Remove previously saved variant folders before a 'change this' regeneration."""
    import shutil

    base = designs_root(root)
    if not base.is_dir():
        return
    resolved_base = base.resolve()
    for entry in list(base.iterdir()):
        if entry.is_symlink() or not entry.is_dir():
            continue
        try:
            entry.resolve().relative_to(resolved_base)
        except ValueError:
            continue
        shutil.rmtree(entry, ignore_errors=True)


# --- JSON parsing helper ---


def extract_json_object(text):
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


def default_model_call(coder, messages):
    from loom.llm import litellm

    kwargs = dict(model=coder.main_model.name, messages=messages, stream=False)
    if coder.main_model.extra_params:
        kwargs.update(coder.main_model.extra_params)
    response = litellm.completion(**kwargs)
    return response.choices[0].message.content or ""


# --- Stitch generation (with clean fallback on timeout / bad key / quota) ---


def download_binary(url, transport=None):
    """Download a Stitch screenshot over HTTPS with a strict byte cap."""
    if not url or not url.lower().startswith("https://"):
        return None
    try:
        with httpx.Client(
            transport=transport, timeout=stitch.DOWNLOAD_TIMEOUT, follow_redirects=True
        ) as client:
            with client.stream("GET", url) as response:
                if response.status_code != 200:
                    return None
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_SCREENSHOT_BYTES:
                        return None
                return bytes(data)
    except httpx.HTTPError:
        return None


def _stitch_prompt(brief, variant_hint, feedback=""):
    parts = [
        f"Design the {brief['main_screen']} for: {brief['idea']}",
        f"Devices: {brief['devices']}",
        f"Tone: {brief['tone']}",
        f"Colors: {brief['colors']}",
        f"Direction: {variant_hint}",
    ]
    if feedback:
        parts.append(f"Requested changes: {feedback}")
    return "\n".join(parts)


def generate_stitch_variants(server, brief, count, root, feedback="", transport=None):
    """Generate count variants of the main screen via Stitch and save them.

    Raises StitchFallbackNeeded on missing server, timeout, auth failure, quota error,
    or any StitchError/McpError so the caller switches cleanly to HTML mockups.
    """
    if server is None:
        raise StitchFallbackNeeded("Stitch MCP server is not connected.")

    count = clamp_variants(count)
    directions = (
        "Minimalist light layout with generous whitespace",
        "Modern dark workspace with crisp accent highlights",
        "Bold editorial card layout with strong visual hierarchy",
    )
    saved = []
    for idx in range(count):
        prompt = _stitch_prompt(brief, directions[idx % len(directions)], feedback=feedback)
        try:
            raw_result = server.call_tool("generate_screen_from_text", dict(prompt=prompt))
            data = stitch.payload(raw_result)
        except Exception as err:
            msg = str(err)
            raise StitchFallbackNeeded(f"Stitch failed: {msg}")

        screen_name = data.get("name") or data.get("screenId") or data.get("id")
        project_id = data.get("projectId") or "default"
        html_url = stitch.download_url(data, "htmlCode")
        html = None
        shot_bytes = None
        try:
            if html_url:
                html = stitch.download(html_url, transport=transport)
                shot_url = stitch.download_url(data, "screenshot")
                if shot_url:
                    shot_bytes = download_binary(shot_url, transport=transport)
            elif screen_name:
                pid, sid = stitch.parse_screen(screen_name, project_id=project_id)
                screen_data, html = stitch.fetch_screen(server, pid, sid, transport=transport)
                shot_url = stitch.download_url(screen_data, "screenshot")
                if shot_url:
                    shot_bytes = download_binary(shot_url, transport=transport)
                project_id, screen_name = pid, sid
        except Exception as err:
            raise StitchFallbackNeeded(f"Stitch download failed: {err}")

        if not html:
            raise StitchFallbackNeeded("Stitch returned no HTML for the generated variant.")

        variant = dict(
            id=f"variant-{idx + 1}",
            title=str(data.get("title") or f"Design {idx + 1}"),
            style=directions[idx % len(directions)],
            notes=f"Generated with Google Stitch for {brief['main_screen']}.",
            html=html,
            screenshot_bytes=shot_bytes,
            project_id=project_id,
            screen_id=screen_name,
        )
        saved.append(save_variant(root, variant, source="stitch"))
        try:
            from loom.usage import record_stitch_usage

            record_stitch_usage(generations=1)
        except Exception:
            pass
    return saved


# --- HTML mockup fallback ---


def validate_html_variants(data, count):
    if not isinstance(data, dict) or not isinstance(data.get("variants"), list):
        raise ValueError("response must be a JSON object with a 'variants' list")
    raw_variants = data["variants"]
    if not raw_variants:
        raise ValueError("'variants' must not be empty")
    normalized = []
    seen = set()
    for idx, item in enumerate(raw_variants[:count]):
        if not isinstance(item, dict):
            raise ValueError("each variant must be an object")
        vid = safe_design_id(item.get("id") or f"variant-{idx + 1}")
        if vid in seen:
            vid = safe_design_id(f"variant-{idx + 1}")
        seen.add(vid)
        html = item.get("html")
        if not isinstance(html, str) or "<" not in html:
            raise ValueError(f"variant {vid!r} must include valid HTML")
        normalized.append(
            dict(
                id=vid,
                title=str(item.get("title") or f"Design {idx + 1}"),
                style=str(item.get("style") or ""),
                notes=str(item.get("notes") or ""),
                html=html,
            )
        )
    return normalized


def parse_html_mockup(text, fallback_id, fallback_style=""):
    """Parse a raw HTML mockup with optional TITLE/STYLE/NOTES header comments.

    Also accepts legacy JSON responses shaped like {"variants": [{...}]} so existing
    mocks and structured-output callers continue to work.
    """
    if not text or not isinstance(text, str):
        raise ValueError("empty response")
    cleaned = text.strip()

    # Accept legacy JSON format transparently if a caller/model returns it
    if cleaned.startswith("{") or cleaned.startswith("```json"):
        try:
            parsed = extract_json_object(cleaned)
            variants = validate_html_variants(parsed, 1)
            return variants[0]
        except Exception:
            pass

    # Strip optional ```html ... ``` markdown fence
    fence = re.search(r"```(?:html)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
    if fence and "<" in fence.group(1):
        cleaned = fence.group(1).strip()

    # Extract optional metadata comments
    title_m = re.search(r"<!--\s*TITLE:\s*([^-\n>][^>\n]*?)\s*-->", cleaned, re.IGNORECASE)
    style_m = re.search(r"<!--\s*STYLE:\s*([^-\n>][^>\n]*?)\s*-->", cleaned, re.IGNORECASE)
    notes_m = re.search(r"<!--\s*NOTES:\s*([^-\n>][^>\n]*?)\s*-->", cleaned, re.IGNORECASE)

    # Locate the start of the actual HTML document
    doc_start = re.search(r"<!doctype\s+html|<html|<body|<div|<main", cleaned, re.IGNORECASE)
    if not doc_start:
        raise ValueError("response did not contain HTML markup")
    html = cleaned[doc_start.start() :].strip()
    if "<" not in html or ">" not in html:
        raise ValueError("response did not contain complete HTML markup")

    return dict(
        id=safe_design_id(fallback_id),
        title=title_m.group(1).strip() if title_m else f"Design {fallback_id.split('-')[-1]}",
        style=style_m.group(1).strip() if style_m else fallback_style,
        notes=notes_m.group(1).strip() if notes_m else "",
        html=html,
    )


def generate_html_variants(coder, brief, count, root, call_model=None, feedback=""):
    """Fallback generator: asks the main model for one self-contained HTML mockup per call.

    Generating raw HTML avoids JSON quote/newline escaping failures across LLMs (such as
    double quotes inside CSS font-family rules or truncated multi-page JSON payloads).
    """
    count = clamp_variants(count)
    invoke = call_model or (lambda messages: default_model_call(coder, messages))
    directions = (
        "Minimalist light layout with generous whitespace and crisp accent color",
        "Modern dark slate workspace with subtle borders and vivid accent highlights",
        "Warm editorial card layout with bold typography and strong visual hierarchy",
    )

    saved = []
    # Support legacy single-call JSON mock that returns all variants at once
    if call_model is not None:
        prompt_parts = [
            f"Project idea: {brief['idea']}",
            f"Design brief:\n{format_brief(brief)}",
            f"Direction: {directions[0]}",
            (
                "Create a self-contained HTML+CSS mockup for the MAIN SCREEN ONLY"
                f" ({brief['main_screen']}). Output raw HTML only; NO <script> tags."
            ),
        ]
        if feedback:
            prompt_parts.append(f"Apply this requested change: {feedback}")
        first_messages = [
            {"role": "system", "content": FALLBACK_SYSTEM_PROMPT},
            {"role": "user", "content": "\n\n".join(prompt_parts)},
        ]
        try:
            first_raw = invoke(first_messages)
            if isinstance(first_raw, str) and (
                first_raw.strip().startswith("{") or first_raw.strip().startswith("```json")
            ):
                parsed = extract_json_object(first_raw)
                variants = validate_html_variants(parsed, count)
                return [save_variant(root, v, source="html-fallback") for v in variants]
            first_variant = parse_html_mockup(first_raw, "variant-1", directions[0])
            saved.append(save_variant(root, first_variant, source="html-fallback"))
        except Exception as err:
            raise DesignChoiceError(f"Could not generate HTML design mockup: {err}")
        start_idx = 1
    else:
        start_idx = 0

    for idx in range(start_idx, count):
        vid = f"variant-{idx + 1}"
        direction = directions[idx % len(directions)]
        prompt_parts = [
            f"Project idea: {brief['idea']}",
            f"Design brief:\n{format_brief(brief)}",
            f"Visual direction for {vid}: {direction}",
            (
                "Create ONE self-contained HTML+CSS mockup for the MAIN SCREEN ONLY"
                f" ({brief['main_screen']}). Output raw HTML only (no JSON, no <script> tags,"
                " keep CSS compact ~60-120 lines)."
            ),
        ]
        if feedback:
            prompt_parts.append(f"Apply this requested change: {feedback}")
        messages = [
            {"role": "system", "content": FALLBACK_SYSTEM_PROMPT},
            {"role": "user", "content": "\n\n".join(prompt_parts)},
        ]

        last_error = None
        for attempt in range(MAX_MODEL_RETRIES + 1):
            try:
                raw = invoke(messages)
                variant = parse_html_mockup(raw, vid, direction)
                saved.append(save_variant(root, variant, source="html-fallback"))
                last_error = None
                break
            except Exception as err:
                last_error = err
                if attempt < MAX_MODEL_RETRIES:
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                f"That output wasn't valid HTML ({err}). "
                                "Reply ONLY with raw HTML starting with <!doctype html>."
                            ),
                        }
                    )
        if last_error is not None:
            raise DesignChoiceError(
                f"Could not generate HTML design mockup for {vid} after "
                f"{MAX_MODEL_RETRIES + 1} attempts: {last_error}"
            )
    return saved


# --- Orchestrating selection & secondary screens ---


def format_terminal_variants(variants, brief, source):
    lines = [
        f"Design options ({source}) for: {brief['main_screen']}",
        "",
    ]
    for idx, var in enumerate(variants, start=1):
        lines.append(f"{idx}. {var['title']} ({var['id']})")
        if var.get("style"):
            lines.append(f"   Style: {var['style']}")
        lines.append(f"   HTML:  {var['html_path']}")
        if var.get("screenshot_path"):
            lines.append(f"   Image: {var['screenshot_path']}")
        lines.append(f"   Notes: {var['notes_path']}")
        lines.append("")
    return "\n".join(lines)


def ask_design_choice(io, variants, brief, source, can_revise=True):
    """Ask the founder to pick a design variant (DesignPicker in web UI, numbered in CLI).

    Returns (selected_id_or_None, change_feedback_or_None).
    """
    io.tool_output(format_terminal_variants(variants, brief, source))
    choices = [f"({i}) {var['id']}" for i, var in enumerate(variants, start=1)]
    if can_revise:
        choices.append("(c)hange this")

    payload = dict(
        brief=brief,
        source=source,
        can_revise=can_revise,
        variants=[
            dict(
                id=v["id"],
                title=v["title"],
                style=v.get("style", ""),
                notes=v.get("notes", ""),
                source=v.get("source", source),
                html=v.get("html", ""),
                html_path=v["html_path"],
                notes_path=v["notes_path"],
                screenshot_path=v.get("screenshot_path"),
            )
            for v in variants
        ],
    )
    answer = io.choice_ask(
        "Which design direction should Building follow?",
        choices,
        default=choices[0],
        design=payload,
    )
    normalized = (answer or "").strip().lower()
    if can_revise and (normalized.startswith("change") or normalized == "c"):
        feedback = (getattr(io, "design_feedback", "") or "").strip()
        if feedback:
            io.design_feedback = ""
        elif getattr(io, "yes", None) is None:
            feedback = io.prompt_ask("What should change in the designs?", default="")
        return None, (feedback or "Make the options more distinct and refined.")

    for i, var in enumerate(variants, start=1):
        if normalized in (f"{i} {var['id']}".lower(), str(i), var["id"].lower()):
            return var["id"], None
    return variants[0]["id"], None


def fallback_design_md(chosen, brief, screen_paths):
    lines = [
        "# Design Specification",
        "",
        f"**Selected variant:** `{chosen['id']}` — {chosen.get('title') or chosen['id']}",
        f"**Source:** {chosen.get('source', 'html-fallback')}",
        f"**Main screen mockup:** `{chosen['html_path']}`",
        "",
        "## Style & Brief",
        "",
        f"- **Style:** {chosen.get('style') or 'Custom'}",
        f"- **Devices:** {brief['devices']}",
        f"- **Tone:** {brief['tone']}",
        f"- **Colors:** {brief['colors']}",
        "- **Fonts:** System UI sans-serif + monospace for code/numbers",
        "- **Spacing:** Consistent 4px/8px spacing scale with comfortable card padding",
        "- **Components:** Header, cards, primary/secondary buttons, inputs, empty/error states",
        "",
    ]
    if chosen.get("notes"):
        lines.extend(["## Notes", "", chosen["notes"], ""])
    if screen_paths:
        lines.append("## Screens")
        lines.append("")
        for title, path in screen_paths:
            lines.append(f"- **{title}:** `{path}`")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_selected_design(root, chosen, brief, coder, call_model=None):
    """Generate secondary screens in the chosen style and write loom-project/DESIGN.md."""
    slug = safe_design_id(chosen["id"])
    folder = design_dir(root, slug)
    screens_dir = folder / "screens"
    screen_paths = [(brief["main_screen"], chosen["html_path"])]
    design_md = None

    invoke = call_model or (lambda messages: default_model_call(coder, messages))
    prompt = (
        f"Chosen main screen ({chosen['id']} — {chosen.get('title', '')}):\n"
        f"Style: {chosen.get('style', '')}\n"
        f"Notes: {chosen.get('notes', '')}\n\n"
        f"Brief:\n{format_brief(brief)}\n\n"
        f"Main screen HTML excerpt:\n{(chosen.get('html') or '')[:6000]}\n\n"
        "Generate these remaining screens in the same style: "
        f"{', '.join(brief['secondary_screens'])}.\n"
        "Also write a concise DESIGN.md covering colors, fonts, spacing, and components."
    )
    messages = [
        {"role": "system", "content": SECONDARY_SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]

    try:
        raw = invoke(messages)
        parsed = extract_json_object(raw)
        if isinstance(parsed, dict):
            if isinstance(parsed.get("design_md"), str) and parsed["design_md"].strip():
                design_md = parsed["design_md"].strip() + "\n"
            raw_screens = parsed.get("screens") or []
            if isinstance(raw_screens, list):
                for idx, screen in enumerate(raw_screens[:4]):
                    if not isinstance(screen, dict) or not isinstance(screen.get("html"), str):
                        continue
                    sc_id = safe_design_id(screen.get("id") or f"screen-{idx + 1}")
                    screens_dir.mkdir(parents=True, exist_ok=True)
                    sc_path = screens_dir / f"{sc_id}.html"
                    sc_path.write_text(screen["html"].replace("\r\n", "\n"), encoding="utf-8")
                    rel = f"{DESIGNS_DIR}/{slug}/screens/{sc_id}.html"
                    screen_paths.append((str(screen.get("title") or sc_id), rel))
    except Exception:
        # Keep the chosen design usable even if secondary screen generation fails
        pass

    if not design_md:
        design_md = fallback_design_md(chosen, brief, screen_paths)

    out_path = Path(root) / DESIGN_DOC
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(design_md, encoding="utf-8")
    return out_path, screen_paths


def design_doc_path(root):
    return Path(root) / DESIGN_DOC

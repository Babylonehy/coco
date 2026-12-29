"""
Stateless instant-suggestion generator.

Given a single observation (plus optional task label and the user's AI tools),
produce a ready-to-use suggestion that the desktop UI can reveal immediately
when the user clicks "Help me with this".

Two kinds of suggestion are produced (decided by the LLM):
  - ``content``  : a finished artifact (email, Slack message, …) to copy.
  - ``delegate`` : a ready-to-paste prompt plus the target tool to hand it to.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from external_api.types import LLMCallMetrics
from proactive_tutor.agents.tutor import TutorAgent
from proactive_tutor.ai_tool_capabilities import (
    format_tool_names,
    get_capabilities_for_tools,
)

_PROMPT_PATH = Path(__file__).parent / "prompts_everyday" / "instant_suggestion.txt"
INSTANT_SYSTEM_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")

_VALID_KINDS = {"content", "delegate"}
_VALID_DIMENSIONS = {"execution", "judgment", "learning", "attention", "motivation"}

# Matches <tag>...</tag>, dot-all and case-insensitive — mirrors the parsing
# convention used for guidance output in tutor_server._process_guidance.
_any_xml_tag_re = re.compile(r"</?[a-zA-Z_][a-zA-Z0-9_]*>", re.IGNORECASE)


def _xml_tag(tag: str, text: str) -> str | None:
    m = re.search(rf"<{tag}>(.*?)</{tag}>", text, re.DOTALL | re.IGNORECASE)
    return m.group(1).strip() if m else None


def _strip_xml_artifacts(text: str) -> str:
    return _any_xml_tag_re.sub("", text).strip()


def _ai_tools_context_block(ai_tools: list[str]) -> str:
    """Build an <ai_tools_context> block, or "" when no tools are configured.

    Mirrors TutorSystem._ai_tools_context_block so the prompt sees the same
    format whether the suggestion is generated pre-session or in-session.
    """
    if not ai_tools:
        return ""
    capability_text = get_capabilities_for_tools(ai_tools)
    if not capability_text:
        return ""
    tool_list = format_tool_names(ai_tools)
    return (
        "<ai_tools_context>\n"
        f"The user has access to the following AI tool(s): {tool_list}\n\n"
        f"{capability_text}\n"
        "</ai_tools_context>"
    )


def _build_user_prompt(
    observation: str,
    task_label: str | None,
    ai_tools: list[str],
    memory: str = "",
    has_screenshots: bool = False,
) -> str:
    parts: list[str] = []
    if task_label:
        parts.append(f"<task_label>\n{task_label}\n</task_label>")
    parts.append(f"<observation>\n{observation}\n</observation>")
    if memory:
        parts.append(f"<memory>\n{memory}\n</memory>")
    if has_screenshots:
        parts.append(
            "<screenshots>\n"
            "Screenshot image(s) of the user's current screen are attached to "
            "this message. Use them as the primary visual context.\n"
            "</screenshots>"
        )
    tools_block = _ai_tools_context_block(ai_tools)
    if tools_block:
        parts.append(tools_block)
    return "\n\n".join(parts)


_VALID_COORDINATE_SPACES = {"logical", "physical", "normalized"}


def _finite_number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num or num in (float("inf"), float("-inf")):
        return None
    return num


def _coerce_mapping(raw: object) -> dict | None:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            return None
    return None


def _normalize_target_rect(raw: object) -> dict | None:
    obj = _coerce_mapping(raw)
    if not obj:
        return None
    x = _finite_number(obj.get("x"))
    y = _finite_number(obj.get("y"))
    width = _finite_number(obj.get("width", obj.get("w")))
    height = _finite_number(obj.get("height", obj.get("h")))
    if x is None or y is None or width is None or height is None:
        return None
    if width <= 0 or height <= 0:
        return None
    rect: dict = {"x": x, "y": y, "width": width, "height": height}
    if isinstance(obj.get("normalized"), bool):
        rect["normalized"] = obj["normalized"]
    space = obj.get("coordinate_space") or obj.get("coordinateSpace")
    if isinstance(space, str) and space.strip().lower() in _VALID_COORDINATE_SPACES:
        rect["coordinate_space"] = space.strip().lower()
    return rect


def _normalize_anchor(raw: object) -> dict | None:
    obj = _coerce_mapping(raw)
    if not obj:
        return None
    x = _finite_number(obj.get("x"))
    y = _finite_number(obj.get("y"))
    if x is None or y is None:
        return None
    anchor: dict = {"x": x, "y": y}
    if isinstance(obj.get("normalized"), bool):
        anchor["normalized"] = obj["normalized"]
    space = obj.get("coordinate_space") or obj.get("coordinateSpace")
    if isinstance(space, str) and space.strip().lower() in _VALID_COORDINATE_SPACES:
        anchor["coordinate_space"] = space.strip().lower()
    return anchor


def _normalize_display_bounds(raw: object) -> dict | None:
    obj = _coerce_mapping(raw)
    if not obj:
        return None
    x = _finite_number(obj.get("x"))
    y = _finite_number(obj.get("y"))
    width = _finite_number(obj.get("width", obj.get("w")))
    height = _finite_number(obj.get("height", obj.get("h")))
    if x is None or y is None or width is None or height is None:
        return None
    if width <= 0 or height <= 0:
        return None
    bounds: dict = {"x": x, "y": y, "width": width, "height": height}
    scale = _finite_number(obj.get("scale_factor", obj.get("scaleFactor")))
    if scale is not None and scale > 0:
        bounds["scale_factor"] = scale
    return bounds


def _parse_instant_suggestion(raw: str) -> dict:
    """Parse the LLM output into a normalized suggestion dict.

    Primary path is the XML-tag format described in the system prompt. Falls
    back to a JSON object if the model returned one instead. Raises ValueError
    when nothing usable can be parsed so the caller can fall back to the
    existing chat flow.
    """
    raw = (raw or "").strip()

    kind = _xml_tag("kind", raw)
    title = _xml_tag("title", raw)
    body = _xml_tag("body", raw)
    target_tool = _xml_tag("targetTool", raw)
    prompt = _xml_tag("prompt", raw)
    dimensions = _xml_tag("dimensions", raw)
    explicit_copy_text = _xml_tag("copy_text", raw) or _xml_tag("copyText", raw)
    raw_target_rect: object = _xml_tag("target_rect", raw) or _xml_tag(
        "targetRect", raw
    )
    raw_anchor: object = _xml_tag("anchor", raw)
    raw_display_bounds: object = _xml_tag("display_bounds", raw) or _xml_tag(
        "displayBounds", raw
    )

    # Fallback: model returned a JSON object instead of XML tags.
    if kind is None and body is None and prompt is None:
        # Imported lazily to avoid a circular import at module load time.
        from proactive_tutor.tutor_server import _extract_json_object

        obj = _extract_json_object(raw)
        if obj:
            kind = obj.get("kind") or kind
            title = obj.get("title") or title
            body = obj.get("body") or body
            target_tool = obj.get("targetTool") or obj.get("target_tool") or target_tool
            prompt = obj.get("prompt") or prompt
            dimensions = obj.get("dimensions")
            explicit_copy_text = (
                obj.get("copy_text") or obj.get("copyText") or explicit_copy_text
            )
            raw_target_rect = (
                obj.get("target_rect") or obj.get("targetRect") or raw_target_rect
            )
            raw_anchor = obj.get("anchor") or raw_anchor
            raw_display_bounds = (
                obj.get("display_bounds")
                or obj.get("displayBounds")
                or raw_display_bounds
            )

    # Accept the XML comma-separated field and JSON arrays. Ignore unknown
    # labels without discarding an otherwise useful suggestion.
    candidates = dimensions.split(",") if isinstance(dimensions, str) else dimensions
    support_dimensions = []
    for value in candidates if isinstance(candidates, list) else []:
        dimension = value.strip().lower() if isinstance(value, str) else ""
        if dimension in _VALID_DIMENSIONS and dimension not in support_dimensions:
            support_dimensions.append(dimension)
    support_dimensions = support_dimensions[:2]

    kind = (kind or "").strip().lower()
    if kind not in _VALID_KINDS:
        # Infer from which payload field is present; default to content.
        kind = "delegate" if (prompt and not body) else "content"

    title = _strip_xml_artifacts(title or "Suggestion")
    body = _strip_xml_artifacts(body) if body else None
    prompt = _strip_xml_artifacts(prompt) if prompt else None
    target_tool = _strip_xml_artifacts(target_tool).lower() if target_tool else None
    explicit_copy_text = (
        _strip_xml_artifacts(explicit_copy_text)
        if isinstance(explicit_copy_text, str) and explicit_copy_text.strip()
        else None
    )

    if kind == "delegate":
        if not prompt:
            raise ValueError("delegate suggestion missing <prompt>")
        if not target_tool:
            target_tool = "chatgpt"
        copy_text = explicit_copy_text or prompt
    else:  # content
        if not body:
            raise ValueError("content suggestion missing <body>")
        copy_text = explicit_copy_text or body

    result: dict = {
        "kind": kind,
        "title": title,
        "body": body,
        "targetTool": target_tool,
        "prompt": prompt,
        "copyText": copy_text,
        "dimensions": support_dimensions,
    }

    target_rect = _normalize_target_rect(raw_target_rect)
    anchor = _normalize_anchor(raw_anchor)
    display_bounds = _normalize_display_bounds(raw_display_bounds)
    if target_rect is not None:
        result["target_rect"] = target_rect
    if anchor is not None:
        result["anchor"] = anchor
    if display_bounds is not None:
        result["display_bounds"] = display_bounds

    return result


def generate_instant_suggestion(
    observation: str,
    task_label: str | None,
    scenario: str,
    ai_tools: list[str],
    model: str,
    memory: str = "",
    image_paths: list[str] | None = None,
) -> dict:
    suggestion, _ = generate_instant_suggestion_with_metrics(
        observation, task_label, scenario, ai_tools, model, memory, image_paths
    )
    return suggestion


def generate_instant_suggestion_with_metrics(
    observation: str,
    task_label: str | None,
    scenario: str,
    ai_tools: list[str],
    model: str,
    memory: str = "",
    image_paths: list[str] | None = None,
) -> tuple[dict, LLMCallMetrics]:
    """Generate a single ready-to-use suggestion for *observation*.

    Blocking (performs LLM I/O); call from a thread in async contexts.

    ``scenario`` is accepted for parity with the observation event and future
    scenario-specific prompts; the current prompt is scenario-agnostic.
    """
    user_prompt = _build_user_prompt(
        observation,
        task_label,
        ai_tools or [],
        memory=memory,
        has_screenshots=bool(image_paths),
    )
    # Instant suggestions may retrieve relevant long-term or recent activity,
    # but never inspect the live screen: their observation/screenshots were
    # already captured by the proactive sensing flow.
    agent = TutorAgent(
        model,
        INSTANT_SYSTEM_PROMPT,
        enable_memory_tool=True,
        enable_screen_tool=False,
    )
    raw, metrics = agent.tutor_with_metrics(
        user_prompt,
        image_paths=image_paths,
        operation="instant_suggestion",
        max_tool_calls=3,
    )
    return _parse_instant_suggestion(raw), metrics

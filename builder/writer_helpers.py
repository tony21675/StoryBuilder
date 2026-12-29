"""UI-independent helpers shared by StoryBuilder's writing interfaces.

Keep this module free of GUI toolkit imports so the PySide6 Writer does not
load the legacy Tkinter interface merely to use prompt and engine helpers.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from builder.continuity_context import select_relevant_locations
from builder.scene_preparation import scene_number_from_label


CONTINUE_PROMPT = (
    "Continue the current passage from where it ended. "
    "Write only new material, without repeating the text already written. "
    "Write a complete continuation of several connected paragraphs, developing the moment "
    "rather than stopping after a single paragraph. Follow where the story leads."
)
CONTINUE_CONTEXT_CHARS = 2000


def build_continue_prompt(existing_text: str) -> str:
    """Include the visible passage ending so Continue respects editor changes."""
    passage_ending = existing_text[-CONTINUE_CONTEXT_CHARS:]
    return f"{CONTINUE_PROMPT}\n\nPassage ending for context:\n{passage_ending}"


def build_rewrite_scene_prompt(scene_prompt: str, author_direction: str = "") -> str:
    """Combine the unchanged scene prompt with optional extra guidance for a rewrite."""
    original = str(scene_prompt or "").strip()
    direction = str(author_direction or "").strip()
    if not direction:
        return original
    return (
        f"{original}\n\n"
        "ADDITIONAL AUTHOR'S DIRECTION FOR THIS REWRITE\n"
        f"{direction}\n\n"
        "Treat this as supplementary guidance for the same scene, not a replacement "
        "scene plan or a request to prepare or advance to another scene. Use it to refine "
        "or add detail while preserving the existing scene's location, characters, intended "
        "events unless the author explicitly asks to change them. "
        "Write a complete replacement scene as natural manuscript prose only."
    )


def build_author_required_direction_prompt(
    prompt: str,
    author_direction: str,
) -> str:
    """Carry the author's original requested events into the Writer as mandatory."""
    original = str(prompt or "").rstrip()
    direction = str(author_direction or "").strip()
    if not direction:
        return original
    if direction in original:
        direction_reference = (
            "The original direction is already included above. Use that exact text as "
            "the authoritative source; do not reinterpret it as optional."
        )
    else:
        direction_reference = "ORIGINAL AUTHOR'S DIRECTION\n" + direction

    requirements = (
        "AUTHOR PRIORITY: REQUIRED EVENTS AND BEATS\n"
        + direction_reference
        + "\n\nEvery concrete event, action, or moment the author explicitly requests "
        "must actually happen in this scene. Do not merely mention it, imply it happened "
        "off-page, substitute another event, omit it, or defer it to a later scene. "
        "The original author direction remains authoritative even if the Planner's "
        "summary leaves something out or phrases it weakly. Preserve the author's other "
        "stated boundaries and preferences too.\n\n"
        "QWEN'S ADDITIONAL BEATS\n"
        "These are secondary creative additions, not authority over the author. Include "
        "only additions that fit naturally and are fully compatible with every part and "
        "the requested order of the original Author's Direction, the selected Scene Cast, "
        "and fixed canon. Do not use an additional beat to repeat, replace, reorder, "
        "weaken, delay, or contradict an author-requested event. If an additional beat "
        "conflicts with the author's direction or cast selection, omit that beat. "
        "Compatible additions may enrich the scene, but they are never a reason to change "
        "what the author asked to happen."
    )
    return f"{original}\n\n{requirements}" if original else requirements


def build_single_scene_scope_prompt(
    prompt: str,
    chapter_number: int | None = None,
    scene_number: int | None = None,
) -> str:
    """Keep one manuscript generation focused on its selected scene."""
    destination = "one manuscript scene"
    if chapter_number is not None and scene_number is not None:
        try:
            destination = (
                f"Chapter {int(chapter_number):02d}, Scene {int(scene_number):02d}"
            )
        except (TypeError, ValueError):
            pass

    scope = (
        "ONE-SCENE SCOPE\n"
        f"Write only {destination}.\n"
        "Keep the prose within that single scene. Do not combine distinct time/place "
        "setups that function as separate scenes, start a second scene, add a second "
        "scene heading, or use a scene break to jump ahead. Treat a later, separate "
        "scene setup as material for a future generation unless the author explicitly "
        "asks to include it in this same scene. Let this scene unfold and end naturally; "
        "do not force a prescribed ending or checklist."
    )
    original = str(prompt or "").rstrip()
    return f"{original}\n\n{scope}" if original else scope


def scene_coordinates_from_prompt(prompt: str) -> tuple[int, int] | None:
    """Read an explicit Chapter NN, Scene NN heading from a prepared scene prompt.

    The prompt heading is more authoritative than the scene picker when an
    unsaved prepared scene is being rewritten or the picker has fallen back
    to the last saved scene after an app restart.
    """
    header_pattern = re.compile(
        r"^\s*(?:#+\s*)?(?:Scene direction:\s*)?"
        r"Chapter\s+(\d+)\s*[,;]\s*Scene\s+(\d+)\b",
        re.IGNORECASE,
    )
    for line in str(prompt or "").splitlines()[:5]:
        match = header_pattern.match(line.strip())
        if match:
            chapter_number, scene_number = map(int, match.groups())
            if chapter_number >= 1 and scene_number >= 1:
                return chapter_number, scene_number
    return None


def resolve_generation_scene_destination(
    prompt: str,
    selected_chapter: int | None,
    selected_scene_label: str | None,
) -> tuple[int, int] | None:
    """Prefer the explicit scene named in the prompt over a stale UI selection."""
    explicit_destination = scene_coordinates_from_prompt(prompt)
    if explicit_destination is not None:
        return explicit_destination
    scene_number = scene_number_from_label(selected_scene_label)
    if selected_chapter is None or scene_number is None:
        return None
    chapter_number = int(selected_chapter)
    if chapter_number < 1:
        return None
    return chapter_number, int(scene_number)


def build_location_context_prompt(
    prompt: str,
    locations: dict,
    supporting_text: str = "",
) -> tuple[str, list[str]]:
    """Add brief details only for saved locations named in the current scene."""
    query = "\n".join(
        part for part in (str(prompt or ""), str(supporting_text or "")) if part
    )
    selected = select_relevant_locations(locations, "", query)
    if not selected:
        return str(prompt or ""), []

    lines = ["BRIEF DETAILS FOR PLACES NAMED IN THIS SCENE"]
    for name, details in selected.items():
        if isinstance(details, str):
            values = [("Description", details)]
        else:
            values = [
                (label, details.get(field))
                for field, label in (
                    ("type", "Type"),
                    ("description", "Description"),
                    ("notable_details", "Notable details"),
                )
                if details.get(field) not in (None, "", [], {})
            ]

        place_lines = []
        remaining = 650
        for label, value in values:
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            value = " ".join(str(value).split())
            if not value or remaining <= 0:
                continue
            if len(value) > remaining:
                value = value[: max(0, remaining - 1)].rstrip() + "…"
            place_lines.append(f"{label}: {value}")
            remaining -= len(value)
        if place_lines:
            lines.append(f"\n[{name}]")
            lines.extend(place_lines)

    if len(lines) == 1:
        return str(prompt or ""), list(selected)
    context = "\n".join(lines)
    base_prompt = str(prompt or "").rstrip()
    enriched = f"{base_prompt}\n\n{context}" if base_prompt else context
    return enriched, list(selected)


def build_revision_prompt(selected_text: str, instruction: str) -> str:
    """Ask the model to revise only the selected passage, following the author's instruction."""
    return (
        "Revise only the selected passage according to the author's instruction. "
        "Return only the revised passage, with no commentary, label, or explanation. "
        "Do not continue beyond the passage. Preserve its intended meaning and events "
        "unless the instruction explicitly asks for a change.\n\n"
        f"Author's instruction:\n{instruction.strip()}\n\n"
        f"Selected passage to revise:\n{selected_text}"
    )


def load_model_for_writing(
    engine: Any,
    model_path: str | Path,
    *,
    system_prompt: str = "",
) -> None:
    """Load a model with its role-specific standing instructions.

    The empty default preserves the legacy Tkinter Writer's existing behavior;
    the PySide6 Writer supplies its explicit Planner or Writer contract.
    """
    engine.start(model_path, system_prompt=str(system_prompt or ""))


def write_from_prompt(engine: Any, prompt: str, on_delta=None) -> str:
    """Send the author's prompt directly to the model, optionally streaming output."""
    return engine.generate(prompt, on_delta=on_delta)

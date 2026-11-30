"""Built-in and user-defined text transformation commands."""
from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class BuiltinCommand:
    id: str
    label: str
    instruction: str
    offline: bool = False


BUILTIN_COMMANDS = (
    BuiltinCommand("fix", "Fix", "Fix grammar, spelling, and punctuation while preserving meaning."),
    BuiltinCommand("improve", "Improve", "Improve clarity, flow, and readability without changing the meaning."),
    BuiltinCommand("shorten", "Shorten", "Make the text more concise while preserving its key information."),
    BuiltinCommand("expand", "Expand", "Expand the text with helpful detail. Do not invent facts."),
    BuiltinCommand("formal", "Formal", "Rewrite the text in a polished, professional tone."),
    BuiltinCommand("casual", "Casual", "Rewrite the text in a natural, friendly, casual tone."),
    BuiltinCommand("reply", "Reply", "Write a concise, context-aware reply to the message. Return the reply only."),
    BuiltinCommand("translate", "Translate", "translate"),
)


def custom_command_id(command: dict[str, str]) -> str:
    return "custom:" + command.get("id", "")


def run_offline_replacement(instruction: str, source: str) -> str:
    """Replace ``{text}`` if present; otherwise treat instruction as a fixed snippet."""
    return instruction.replace("{text}", source)


def convert_swiftslate_commands(items: list[dict]) -> list[dict[str, str]]:
    """Convert SwiftSlate's trigger/prompt/type export to LingoScreen commands."""
    converted: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("The SwiftSlate command file contains an invalid entry.")
        trigger = item.get("trigger")
        prompt = item.get("prompt")
        command_type = item.get("type", "AI")
        if not isinstance(trigger, str) or not trigger.strip() or not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Each SwiftSlate command needs a trigger and a prompt.")
        name = trigger.strip().removeprefix("?").strip()
        if not name:
            raise ValueError("A SwiftSlate command has an empty trigger.")
        key = name.casefold()
        if key in seen:
            raise ValueError("The SwiftSlate command file contains duplicate triggers.")
        seen.add(key)
        kind = "replace" if str(command_type).casefold() in {"replace", "replacement", "offline"} else "ai"
        instruction = prompt.strip()
        # Keep health commands educational instead of recommending medication.
        if name.casefold() == "pharma":
            instruction = ("Give general, age-appropriate information about medicines used for the condition, "
                           "including common purposes and important risks. Do not choose or prescribe a medicine, "
                           "give a personal dose, or replace advice from a doctor or pharmacist. Encourage the user "
                           "to discuss treatment with a trusted adult and qualified health professional.")
        # Song-lyric continuation is outside this command's supported use.
        if name.casefold() == "lyrics":
            instruction = ("If the user provides song lyrics, summarize or discuss their meaning and themes. "
                           "You may help identify a song from a short user-provided excerpt, but do not continue "
                           "or provide non-user-provided copyrighted lyrics. Offer a brief summary instead.")
        command_id = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-") or "command"
        converted.append({"id": f"swiftslate-{command_id}", "name": name,
                          "kind": kind, "instruction": instruction})
    if not converted:
        raise ValueError("The SwiftSlate command file contains no commands.")
    return converted


def merge_imported_commands(existing: list[dict[str, str]], incoming: list[dict[str, str]]) -> list[dict[str, str]]:
    """Add imported commands without deleting existing commands or duplicating IDs."""
    result = [dict(item) for item in existing]
    positions = {item.get("id"): index for index, item in enumerate(result)}
    names = {item.get("name", "").casefold() for item in result}
    for item in incoming:
        command = dict(item)
        command_id = command["id"]
        if command_id in positions:
            result[positions[command_id]] = command
            continue
        base_name = command["name"]
        candidate = base_name
        suffix = 2
        while candidate.casefold() in names:
            candidate = f"{base_name} (SwiftSlate {suffix})"
            suffix += 1
        command["name"] = candidate
        names.add(candidate.casefold())
        positions[command_id] = len(result)
        result.append(command)
    return result

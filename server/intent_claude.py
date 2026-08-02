"""Claude API fallback for natural-language commands.

When the rules-based parser does not match, this module asks Claude (Haiku)
to translate the user's text into a structured Command via tool use.
"""
from __future__ import annotations

import anthropic

from server.intent import Command, OSCMessage

_MODEL = "claude-haiku-4-5"
_MAX_TOKENS = 256

_SYSTEM = """You translate natural-language user input into REAPER DAW control actions.

Pick exactly ONE tool. Each tool maps to a specific REAPER operation:
- transport: play, stop, pause, record, rewind, fast-forward
- scrub_to: move the playhead to a specific time in seconds
- track_mute: mute or unmute a specific track by 1-based index
- track_arm: record-arm or unarm a specific track by 1-based index
- no_match: use ONLY if the request truly does not correspond to any REAPER control

Interpret intent liberally:
- "kill", "silence", "shut up", "drop out" -> mute
- "bring back", "unmute", "listen to" -> unmute
- "arm", "record enable", "get ready to record" -> arm
- "disarm", "stop recording on" -> unarm
- "go", "start", "hit it", "could you start playing" -> play (transport)
- "halt", "kill it", "stop everything" -> stop (transport)
- "scrub to 30", "jump to 1:05", "go to minute 2" -> scrub_to (convert mm:ss to seconds)
- Map ordinals ("the third", "first one", "second track") to 1-based integers.

If the user gives a chitchat, question, or otherwise non-actionable input, use no_match."""

_TOOLS = [
    {
        "name": "transport",
        "description": "Control REAPER transport: play, stop, pause, record, rewind, or fast-forward.",
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["play", "stop", "pause", "record", "rewind", "forward"],
                }
            },
            "required": ["action"],
        },
    },
    {
        "name": "scrub_to",
        "description": "Move the playhead to a specific time, expressed in seconds from the project start.",
        "input_schema": {
            "type": "object",
            "properties": {
                "seconds": {"type": "number", "minimum": 0},
            },
            "required": ["seconds"],
        },
    },
    {
        "name": "track_mute",
        "description": "Mute or unmute a specific track by 1-based index.",
        "input_schema": {
            "type": "object",
            "properties": {
                "track": {"type": "integer", "minimum": 1},
                "muted": {
                    "type": "boolean",
                    "description": "true to mute, false to unmute",
                },
            },
            "required": ["track", "muted"],
        },
    },
    {
        "name": "track_arm",
        "description": "Record-arm or unarm a specific track by 1-based index.",
        "input_schema": {
            "type": "object",
            "properties": {
                "track": {"type": "integer", "minimum": 1},
                "armed": {
                    "type": "boolean",
                    "description": "true to arm, false to unarm",
                },
            },
            "required": ["track", "armed"],
        },
    },
    {
        "name": "no_match",
        "description": "Use when the user's input does not correspond to any REAPER command.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reason": {"type": "string"},
            },
            "required": ["reason"],
        },
    },
]


def _build_command(tool_name: str, args: dict) -> Command | None:
    if tool_name == "transport":
        action = args.get("action")
        if action == "stop":
            return Command(
                name="stop",
                messages=(
                    OSCMessage("/stop", 1.0),
                    OSCMessage("/forward", 0.0),
                    OSCMessage("/rewind", 0.0),
                ),
            )
        addresses = {
            "play": "/play",
            "pause": "/pause",
            "record": "/record",
            "rewind": "/rewind",
            "forward": "/forward",
        }
        addr = addresses.get(action)
        if addr is None:
            return None
        return Command(name=action, messages=(OSCMessage(addr, 1.0),))

    if tool_name == "scrub_to":
        seconds = float(args.get("seconds", 0))
        if seconds < 0:
            return None
        return Command(
            name=f"scrub to {seconds:g}s",
            messages=(OSCMessage("/time", seconds),),
        )

    if tool_name == "track_mute":
        track = int(args.get("track", 0))
        muted = bool(args.get("muted"))
        if track < 1:
            return None
        verb = "mute" if muted else "unmute"
        return Command(
            name=f"{verb} track {track}",
            messages=(OSCMessage(f"/track/{track}/mute", 1.0 if muted else 0.0),),
        )

    if tool_name == "track_arm":
        track = int(args.get("track", 0))
        armed = bool(args.get("armed"))
        if track < 1:
            return None
        verb = "arm" if armed else "unarm"
        return Command(
            name=f"{verb} track {track}",
            messages=(OSCMessage(f"/track/{track}/recarm", 1.0 if armed else 0.0),),
        )

    return None  # no_match or unknown tool


_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


def parse(text: str) -> Command | None:
    """Translate text into a Command via Claude. Returns None if Claude returns no_match.

    Raises anthropic.APIError subclasses on API failures (caller should handle).
    """
    client = _get_client()
    response = client.messages.create(
        model=_MODEL,
        max_tokens=_MAX_TOKENS,
        system=[
            {
                "type": "text",
                "text": _SYSTEM,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        tools=_TOOLS,
        tool_choice={"type": "any"},
        messages=[{"role": "user", "content": text}],
    )

    for block in response.content:
        if block.type == "tool_use":
            return _build_command(block.name, block.input)
    return None

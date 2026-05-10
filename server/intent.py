import re
from dataclasses import dataclass


@dataclass(frozen=True)
class OSCMessage:
    address: str
    value: float | int | str | None = 1.0


@dataclass(frozen=True)
class Command:
    name: str
    messages: tuple[OSCMessage, ...]


def _one(name: str, address: str, value: float = 1.0) -> Command:
    return Command(name=name, messages=(OSCMessage(address, value),))


# `stop` releases held FF/RW state in addition to stopping playback,
# because REAPER's /forward and /rewind are press-and-hold (boolean) by default.
_STOP = Command(
    name="stop",
    messages=(
        OSCMessage("/stop", 1.0),
        OSCMessage("/forward", 0.0),
        OSCMessage("/rewind", 0.0),
    ),
)

_SIMPLE: dict[str, Command] = {
    "play": _one("play", "/play"),
    "stop": _STOP,
    "pause": _one("pause", "/pause"),
    "record": _one("record", "/record"),
    "rec": _one("record", "/record"),
    "rewind": _one("rewind", "/rewind"),
    "rw": _one("rewind", "/rewind"),
    "forward": _one("forward", "/forward"),
    "fast forward": _one("forward", "/forward"),
    "ff": _one("forward", "/forward"),
}

_SCRUB_RE = re.compile(
    r"^(?:(?:go|scrub|jump|seek)\s+to|goto|seek)\s+"
    r"(?P<seconds>\d+(?:\.\d+)?)\s*"
    r"(?:s|sec|secs|seconds?)?$",
    re.IGNORECASE,
)

_ORDINALS: dict[str, int] = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
}

# verb_phrase -> (osc_address_template, osc_value, canonical_verb)
_TRACK_VERBS: dict[str, tuple[str, float, str]] = {
    "mute": ("/track/{n}/mute", 1.0, "mute"),
    "unmute": ("/track/{n}/mute", 0.0, "unmute"),
    "arm": ("/track/{n}/recarm", 1.0, "arm"),
    "record arm": ("/track/{n}/recarm", 1.0, "arm"),
    "record enable": ("/track/{n}/recarm", 1.0, "arm"),
    "rec arm": ("/track/{n}/recarm", 1.0, "arm"),
    "unarm": ("/track/{n}/recarm", 0.0, "unarm"),
    "disarm": ("/track/{n}/recarm", 0.0, "unarm"),
    "record disable": ("/track/{n}/recarm", 0.0, "unarm"),
}

_TRACK_NUM_STRIP_LEAD = re.compile(r"^(?:the\s+)?(?:track\s+)?", re.IGNORECASE)
_TRACK_NUM_STRIP_TRAIL = re.compile(r"\s+track$", re.IGNORECASE)


def _extract_track_number(text: str) -> int | None:
    s = _TRACK_NUM_STRIP_LEAD.sub("", text.strip(), count=1)
    s = _TRACK_NUM_STRIP_TRAIL.sub("", s).strip().lower()
    if not s:
        return None
    if s.isdigit():
        n = int(s)
        return n if n >= 1 else None
    return _ORDINALS.get(s)


def _parse_track(text: str) -> Command | None:
    for verb in sorted(_TRACK_VERBS.keys(), key=len, reverse=True):
        if text == verb or text.startswith(verb + " "):
            n = _extract_track_number(text[len(verb):])
            if n is None:
                return None
            address_tpl, value, canonical = _TRACK_VERBS[verb]
            return Command(
                name=f"{canonical} track {n}",
                messages=(OSCMessage(address_tpl.format(n=n), value),),
            )
    return None


def parse(text: str) -> Command | None:
    cleaned = text.strip().lower()
    if not cleaned:
        return None
    if cleaned in _SIMPLE:
        return _SIMPLE[cleaned]
    m = _SCRUB_RE.match(cleaned)
    if m:
        seconds = float(m.group("seconds"))
        return Command(
            name=f"scrub to {seconds:g}s",
            messages=(OSCMessage("/time", seconds),),
        )
    track_cmd = _parse_track(cleaned)
    if track_cmd is not None:
        return track_cmd
    return None


def known_commands() -> list[str]:
    return [
        "play", "stop", "pause",
        "record (or rec)",
        "rewind (or rw)",
        "forward (or ff)",
        "go to <seconds>",
        "mute / unmute track <n>",
        "arm / unarm track <n>",
    ]

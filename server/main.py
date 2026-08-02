from pathlib import Path

from dotenv import load_dotenv

# Load .env (ANTHROPIC_API_KEY) before importing modules that may use it.
# override=True so .env wins over any pre-existing env var (e.g. an empty
# placeholder injected by a parent process).
load_dotenv(Path(__file__).parent.parent / ".env", override=True)

import anthropic  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from server import intent_claude  # noqa: E402
from server.intent import known_commands, parse  # noqa: E402
from server.osc_client import OSCClient  # noqa: E402

REAPER_HOST = "127.0.0.1"
REAPER_PORT = 8000

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="Reaper Control")
osc = OSCClient(host=REAPER_HOST, port=REAPER_PORT)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class CommandRequest(BaseModel):
    text: str


class CommandResponse(BaseModel):
    ok: bool
    text: str
    command: str | None = None
    osc_addresses: list[str] = []
    matched_by: str | None = None  # "rules" | "claude" | None
    message: str


@app.get("/", include_in_schema=False)
def root() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/command", response_model=CommandResponse)
def handle_command(req: CommandRequest) -> CommandResponse:
    cmd = parse(req.text)
    matched_by: str | None = "rules" if cmd is not None else None

    if cmd is None:
        try:
            cmd = intent_claude.parse(req.text)
        except anthropic.AuthenticationError:
            return CommandResponse(
                ok=False,
                text=req.text,
                message="Claude API key invalid or missing. Check .env and restart the server.",
            )
        except anthropic.APIError as e:
            return CommandResponse(
                ok=False,
                text=req.text,
                message=f"Claude API error: {type(e).__name__}: {e}",
            )
        if cmd is not None:
            matched_by = "claude"

    if cmd is None:
        return CommandResponse(
            ok=False,
            text=req.text,
            matched_by="claude",
            message=(
                f"Couldn't map that to a REAPER command. "
                f"Rule-matched commands: {', '.join(known_commands())}"
            ),
        )

    for msg in cmd.messages:
        osc.send(msg.address, msg.value)
    sent = ", ".join(f"{m.address} {m.value}" for m in cmd.messages)
    return CommandResponse(
        ok=True,
        text=req.text,
        command=cmd.name,
        osc_addresses=[m.address for m in cmd.messages],
        matched_by=matched_by,
        message=f"Sent {sent}",
    )

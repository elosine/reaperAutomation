from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from server.intent import known_commands, parse
from server.osc_client import OSCClient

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
    message: str


@app.get("/", include_in_schema=False)
def root() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/command", response_model=CommandResponse)
def handle_command(req: CommandRequest) -> CommandResponse:
    cmd = parse(req.text)
    if cmd is None:
        return CommandResponse(
            ok=False,
            text=req.text,
            message=f"Unknown command. Try: {', '.join(known_commands())}",
        )
    for msg in cmd.messages:
        osc.send(msg.address, msg.value)
    sent = ", ".join(f"{m.address} {m.value}" for m in cmd.messages)
    return CommandResponse(
        ok=True,
        text=req.text,
        command=cmd.name,
        osc_addresses=[m.address for m in cmd.messages],
        message=f"Sent {sent}",
    )

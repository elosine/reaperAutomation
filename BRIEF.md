# Voice-Controlled Reaper: Implementation Brief

## Project summary

Build a system that lets the user issue voice commands from their phone to control Reaper (a digital audio workstation) running on their desktop. Audio is captured on the phone, transcribed and interpreted in the cloud, and translated into OSC messages sent to Reaper by a thin agent running on the user's desktop.

This is **v1** of a larger project. Keep the architecture modular so future phases (audio analysis, multi-tier model routing, mobile control surface UI, two-way state sync from Reaper) can plug in without rewrites.

## Scope for v1

**In scope:**
- Phone PWA with push-to-talk voice input
- Cloud server that handles transcription, intent parsing, and command dispatch
- Desktop agent that receives commands and sends OSC to Reaper
- Initial command library: transport (play, stop, record, rewind, fast-forward), scrub-to-time, track mute/unmute, track record-arm/unarm
- TLS, token-based auth
- Confirmation feedback to the phone (text + optional browser TTS)

**Out of scope for v1:**
- Two-way state sync from Reaper back to phone
- Audio analysis (LUFS, spectral, etc.)
- Multi-tier model routing (one Claude model handles intent parsing)
- Macros, conversational context, dynamic ReaScript generation
- Offline/local-fallback mode
- Multi-user support

## Architecture

```
┌─────────────────┐         ┌──────────────────────────┐         ┌──────────────────┐
│   Phone PWA     │  HTTPS  │   Hetzner Cloud VPS      │   WSS   │  Desktop Agent   │   OSC    ┌────────┐
│  - Mic capture  │ ──────► │  - FastAPI server        │ ──────► │  (user machine)  │ ───────► │ Reaper │
│  - Push-to-talk │   WSS   │  - STT (Whisper API)     │         │  - WS client     │ localhost└────────┘
│  - Feedback UI  │ ◄────── │  - Claude intent parser  │ ◄────── │  - OSC sender    │
└─────────────────┘         │  - Command dispatcher    │         └──────────────────┘
                            └──────────────────────────┘
```

Four components, each with a single responsibility. The desktop agent connects **outbound** to the cloud server (no inbound port required, sidesteps NAT/firewall issues on home networks).

## Technology stack

- **Cloud server:** Python 3.11+, FastAPI, `uvicorn`, `websockets`
- **Speech-to-text:** OpenAI Whisper API (v1). Abstract behind an interface so it can be swapped for self-hosted `faster-whisper` later.
- **Intent parsing:** Anthropic Claude API (`claude-haiku-4-5` to start). Rules-based parser as Tier 0; Claude as fallback when no rule matches.
- **Desktop agent:** Python 3.11+, `python-osc`, `websockets`
- **Phone client:** Progressive Web App. Plain HTML/CSS/JS or a lightweight framework (Svelte or Alpine.js if needed). No React for v1.
- **Reverse proxy / TLS:** Caddy (preferred for automatic Let's Encrypt) on the VPS
- **Reaper:** OSC enabled in Preferences → Control/OSC/web, listening on `127.0.0.1:8000` using the bundled `Default.ReaperOSC` config

## Component specifications

### Cloud server (`server/`)

**Endpoints:**
- `GET /` — serves the PWA static files
- `POST /transcribe` — accepts an audio blob from the phone, returns transcription + dispatched command result
- `WS /agent` — persistent WebSocket connection from the desktop agent. Server pushes commands; agent reports status.
- `WS /phone` — optional in v1; can be added later for streaming feedback. For v1, HTTP POST to `/transcribe` is sufficient.

**Auth:**
- A single shared secret token loaded from environment variable `RVR_AUTH_TOKEN`.
- Phone sends it as a bearer token on `/transcribe`.
- Agent sends it as a query param or header on the WebSocket connect.
- Reject any connection or request without a valid token.

**Pipeline on `/transcribe`:**
1. Receive audio blob (accept both `audio/webm` and `audio/mp4` to cover Android and iOS).
2. Forward to Whisper API, receive transcription.
3. Pass transcription to intent parser:
   - Try rules-based matcher against `commands.toml`.
   - If no match, call Claude with the transcription + the command library as context, requesting a structured JSON response via tool use.
4. If a valid command is produced, push it to the connected agent over the `/agent` WebSocket.
5. Return JSON to phone: `{transcription, command, status, message}`.

**Command library (`commands.toml`):**

Single source of truth for all supported commands. Both the rules parser and the Claude prompt are generated from this file. Example shape:

```toml
[commands.play]
osc_address = "/play"
osc_value = 1
phrases = ["play", "start", "go"]
description = "Start playback"

[commands.stop]
osc_address = "/stop"
osc_value = 1
phrases = ["stop", "halt"]
description = "Stop playback"

[commands.track_mute]
osc_address = "/track/{track}/mute"
osc_value = 1
parameters = ["track"]
phrases = ["mute track {track}", "mute the {track} track"]
description = "Mute a specific track by number"

[commands.track_unmute]
osc_address = "/track/{track}/mute"
osc_value = 0
parameters = ["track"]
phrases = ["unmute track {track}"]
description = "Unmute a specific track by number"

[commands.track_arm]
osc_address = "/track/{track}/recarm"
osc_value = 1
parameters = ["track"]
phrases = ["arm track {track}", "record enable track {track}"]
description = "Record-arm a specific track"

[commands.track_unarm]
osc_address = "/track/{track}/recarm"
osc_value = 0
parameters = ["track"]
phrases = ["unarm track {track}", "disarm track {track}"]
description = "Disable record-arm on a specific track"

[commands.scrub_to]
osc_address = "/time"
parameters = ["seconds"]
phrases = ["go to {seconds} seconds", "scrub to {seconds}"]
description = "Move playhead to a specific time in seconds"
```

Note: OSC addresses above follow Reaper's default OSC pattern config. Verify exact addresses against the active `Default.ReaperOSC` file at implementation time, since some addresses use slightly different formats (e.g., `/track/{n}/mute` vs `/track/mute/{n}`).

### Desktop agent (`agent/`)

A small Python program that:
- Loads `agent_config.toml` (server URL, auth token, OSC host/port).
- Maintains a persistent WebSocket connection to the cloud server with exponential-backoff reconnect.
- Receives JSON command messages of the form `{osc_address: "/track/3/mute", osc_value: 1}`.
- Sends them via `python-osc` to `127.0.0.1:8000`.
- Logs every received command and OSC dispatch.
- Optionally reports status messages back to the server (`{status: "sent", command: "..."}`).

Should run as a long-lived foreground process for v1. Background daemonization (launchd / Task Scheduler) is a v1.1 concern.

### Phone PWA (`pwa/`)

A single-page web app that:
- Is installable to the home screen (manifest.json, icons, service worker stub).
- Displays one large push-to-talk button.
- On press: starts `MediaRecorder` capturing mic audio.
- On release: stops recording, POSTs the blob to `/transcribe` with the auth token.
- Shows the returned transcription and command status as a feed.
- Optionally uses the browser's `SpeechSynthesis` API to speak feedback aloud.
- Stores the auth token in `localStorage` after a one-time pairing step (a settings screen with a token input field).

**iOS specifics:**
- `MediaRecorder` produces `audio/mp4` on iOS Safari, `audio/webm` on most other browsers — server must accept both.
- Mic permission must be requested on first user interaction.
- "Add to Home Screen" gives near-native feel.

## File structure

```
reaper-voice/
├── server/
│   ├── main.py                  # FastAPI entry point
│   ├── transcribe.py            # Whisper API wrapper
│   ├── intent/
│   │   ├── rules.py             # Rules-based parser
│   │   └── claude.py            # Claude API fallback
│   ├── dispatch.py              # Pushes commands to agent WS
│   ├── auth.py                  # Token validation
│   ├── commands.toml            # Command library
│   ├── config.toml              # Server config
│   └── requirements.txt
├── agent/
│   ├── main.py                  # WS client + OSC sender
│   ├── agent_config.toml        # Server URL, token, OSC config
│   └── requirements.txt
├── pwa/
│   ├── index.html
│   ├── app.js
│   ├── style.css
│   ├── manifest.json
│   ├── service-worker.js
│   └── icons/
├── deploy/
│   ├── Caddyfile                # TLS + reverse proxy config
│   └── systemd/
│       └── reaper-voice.service # Server unit file
└── README.md
```

## Implementation phases

Build in this order. Each phase produces a working, testable artifact.

### Phase 0 — Infrastructure setup
- Provision Hetzner Cloud VM (Ubuntu 24.04, CX22 or CPX11 tier).
- Point a subdomain at it (e.g., `reaper.example.com`).
- Install Caddy with automatic Let's Encrypt.
- Install Python 3.11+, set up project skeleton.
- Configure Reaper on desktop: enable OSC, listen on `127.0.0.1:8000`.

### Phase 1 — Skeleton end-to-end (no voice, no AI)
- Implement `/agent` WebSocket on server. Implement desktop agent WS client.
- Phone: a single "Play" button that sends a hardcoded `{command: "play"}` to a `/test` endpoint via HTTPS.
- Server forwards directly to agent. Agent sends OSC `/play` to Reaper.
- **Acceptance:** Tap Play on phone → Reaper plays.

### Phase 2 — Voice capture and transcription
- Replace Play button with push-to-talk button using `MediaRecorder`.
- POST audio blob to `/transcribe`. Server runs it through Whisper API.
- Server returns transcription to phone (no command dispatch yet).
- **Acceptance:** Hold button, speak, see transcription on phone screen.

### Phase 3 — Rules-based intent parsing and dispatch
- Implement `commands.toml` and rules-based parser.
- On match, server dispatches command to agent. Agent sends OSC.
- **Acceptance:** Say "play" → Reaper plays. Say "mute track three" → track 3 mutes.

### Phase 4 — Claude fallback
- When rules parser returns no match, call Claude with transcription + command library as system prompt.
- Use Claude's tool-use feature to get a structured command back.
- Dispatch as in Phase 3.
- **Acceptance:** Say "kill the third track" or "could you start playing" — Claude maps to the correct command.

### Phase 5 — Feedback to phone
- Server returns `{transcription, command, status, message}` from `/transcribe`.
- Phone displays it; optionally speaks it via `SpeechSynthesis`.
- **Acceptance:** Every command produces visible/audible confirmation on the phone.

### Phase 6 — Auth and TLS hardening
- Enforce bearer-token auth on `/transcribe` and `/agent` WebSocket.
- Verify Caddy is serving valid TLS for both phone and agent connections.
- Add a simple pairing screen on the PWA for entering the token.
- **Acceptance:** Connections without a valid token are rejected.

### Phase 7 — Command library expansion
- Add the remaining v1 commands (record, rewind, fast-forward, scrub-to-time, all track operations).
- Verify each against Reaper's default OSC config.
- **Acceptance:** Full v1 command set works end-to-end.

## Configuration files (templates the implementer should create)

`server/config.toml`:

```toml
[server]
host = "0.0.0.0"
port = 8080

[stt]
provider = "openai_whisper_api"
model = "whisper-1"

[claude]
model = "claude-haiku-4-5"
max_tokens = 512

[auth]
# token loaded from RVR_AUTH_TOKEN env var
```

`agent/agent_config.toml`:

```toml
[server]
url = "wss://reaper.example.com/agent"
# token loaded from RVR_AUTH_TOKEN env var

[osc]
host = "127.0.0.1"
port = 8000
```

## Environment variables required

- `RVR_AUTH_TOKEN` — shared secret between phone, agent, and server (set on server and agent, entered manually into phone PWA).
- `OPENAI_API_KEY` — for Whisper API (server only).
- `ANTHROPIC_API_KEY` — for Claude (server only).

## Known constraints and gotchas

- **iOS audio format**: `MediaRecorder` on iOS Safari produces `audio/mp4`; on Chrome/Firefox/Android typically `audio/webm`. Server must accept both. Whisper API handles both natively.
- **Mic permission on iOS**: must be requested in response to a user gesture (button press), not on page load.
- **Reaper OSC address quirks**: the bundled `Default.ReaperOSC` file is the source of truth for exact address formats. Verify each address before adding to `commands.toml`.
- **Latency budget**: phone → cloud → STT → Claude → cloud → agent → Reaper. Expect 1–3 seconds total round trip in v1. Acceptable for transport; will feel sluggish for scrubbing. Scrubbing UX may need rethinking later (continuous slider over WS, not voice).
- **Reaper not running**: agent should not crash; should log and continue. OSC over UDP is fire-and-forget so there's no delivery confirmation — that's a v2 problem.
- **Single agent assumption**: server assumes one connected agent at a time. If multiple connect, last one wins (or reject; implementer's choice — document the decision).

## Decisions still pending from the user

These should be confirmed before or during Phase 0:

1. **Hetzner specifics**: confirm Hetzner Cloud VPS (assumed Ubuntu 24.04). Tier preference?
2. **Domain**: which subdomain will be used?
3. **Desktop OS**: macOS or Windows? Affects agent install/run instructions.
4. **Phone OS**: iPhone or Android primary? Affects which audio format gets exercised first.
5. **Push-to-talk style**: hold-to-talk (release to send) or tap-to-toggle (tap to start, tap to stop)? Recommend hold-to-talk for v1.

## Success criteria for v1

- User taps and holds the button on their phone, says "play," releases, and Reaper begins playback within 3 seconds.
- All commands in the v1 set work reliably with both literal phrasing and reasonable paraphrases.
- System recovers gracefully from agent disconnect, server restart, and Reaper not running.
- All connections are TLS-encrypted and token-authenticated.

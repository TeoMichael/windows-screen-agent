# Windows Screen Agent

Windows Screen Agent is a Windows-first screen automation assistant. It captures the current screen, asks a planner backend for a short structured action plan, validates those actions, executes them locally, and repeats until the task is complete or the user stops it.

This project is for personal practice, sandbox labs, forms, and repetitive local tasks. Do not use it for graded, proctored, honor-code-bound exams, credential harvesting, payment flows, production administration, or automation that violates a site's terms.

## Current Status

This repository is runnable as a developer preview:

- `WSA_PLANNER=codex` is the default and uses your local Codex CLI as the planner backend.
- `WSA_PLANNER=openai` uses the OpenAI Responses API instead.
- `WSA_PLANNER=ollama` uses a local Ollama vision model for offline runs.
- `WSA_PLANNER=auto` tries local Ollama first, then Codex, then OpenAI when an API key is configured.
- `python -m pytest -q` runs the sample test suite.
- `windows-screen-agent run` and `run-once` can move/click/type on the active Windows desktop.
- `windows-screen-agent answer-once` captures one screenshot, copies an answer-only result to the clipboard, and does not move the mouse.
- `windows-screen-agent tray` runs in the background and exposes global start/stop hotkeys.
- `windows-screen-agent install-autostart` installs a per-user Windows Startup shortcut so the tray listener starts after login.

## Requirements

- Windows 10 or 11
- Python 3.11+
- Codex CLI installed and logged in for the default `codex` backend, an OpenAI API key in `OPENAI_API_KEY` for the `openai` backend, or Ollama with a local vision model for the `ollama` backend

Use a normal Windows Python installation from python.org or the Microsoft Store. Avoid MSYS/Cygwin Python for this project because some Windows wheels may not install cleanly there.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

The default backend is Codex:

```powershell
$env:WSA_PLANNER = "codex"
$env:CODEX_BIN = "codex"
$env:WSA_MODE = "auto"
```

Use OpenAI API instead:

```powershell
$env:WSA_PLANNER = "openai"
$env:OPENAI_API_KEY = "your-api-key"
```

Use Ollama offline instead:

```powershell
ollama pull qwen3-vl:8b
ollama serve
$env:WSA_PLANNER = "ollama"
$env:OLLAMA_MODEL = "qwen3-vl:8b"
windows-screen-agent doctor
```

The model must be downloaded while you still have internet access. After that, keep the Ollama app or `ollama serve` running locally through `http://localhost:11434`, so the planner can keep working without OpenAI or Codex network access.

## Commands

```powershell
windows-screen-agent run-once
windows-screen-agent answer-once
windows-screen-agent run
windows-screen-agent status
windows-screen-agent stop
windows-screen-agent doctor
windows-screen-agent tray
windows-screen-agent start-tray
windows-screen-agent install-autostart
windows-screen-agent uninstall-autostart
python -m pytest -q
```

## Safe First Run

Run these commands after installing:

```powershell
windows-screen-agent doctor
python -m pytest -q
```

`doctor` checks whether your selected planner backend is ready. Tests validate the parser, runner, config, sample form, and planner wrappers without moving the mouse.

For a visible local sample, open `samples/sample_form.html`, select a backend, focus the browser window, and run:

```powershell
windows-screen-agent run-once --note "This is the local sample form. Fill the name field with Sample User."
```

## Tray, Background Mode, And Hotkeys

The tray wrapper exposes Run, Stop, and Quit actions. For the current session, start it hidden in the background:

```powershell
windows-screen-agent start-tray
```

To start the tray automatically after Windows login, install the per-user Startup shortcut:

```powershell
windows-screen-agent install-autostart
```

Remove it with:

```powershell
windows-screen-agent uninstall-autostart
```

For debugging, you can still run the tray in the foreground:

```powershell
windows-screen-agent tray
```

Default global hotkeys:

- `Ctrl+Alt+Enter`: start a background `run`.
- `Ctrl+Alt+Backspace`: request an emergency stop.
- `Ctrl+Alt+\`: capture one screenshot, produce an answer-only result, copy it to the clipboard, and return to idle.

The first tray menu row shows the current status, such as `Status: Idle`, `Status: Working - step 3: plan (fast)`, `Status: Stopped`, or `Status: Timeout`. The second row shows the last answer text. Keep the tray process running while using hotkeys. The tray `Model` submenu can switch between Auto, Codex, OpenAI, and Ollama for later hotkey runs.

Answer-only mode never clicks or types. It writes the full answer to the Windows clipboard and stores it in `%USERPROFILE%\.windows-screen-agent\answer.txt`. For short multiple-choice results, the tray icon cycles tokens such as `1A`, `2B`, and `3C` until the next `Ctrl+Alt+\` capture. For longer free-text answers, the icon shows `TXT` while the clipboard keeps the full response.

## Configuration

- `WSA_PLANNER`: `codex`, `openai`, `ollama`, or `auto`. Defaults to `codex`.
- `WSA_MODE`: `auto`, `fast`, or `careful`. Defaults to `auto`; simple quiz/form runs use `fast`, complex/security/lab notes use `careful`.
- `CODEX_BIN`: Codex executable used when `WSA_PLANNER=codex`. Defaults to `codex`.
- `CODEX_MODEL`: optional default Codex model passed to `codex exec --model`.
- `CODEX_MODEL_FAST`: optional Codex model for `fast` profile.
- `CODEX_MODEL_CAREFUL`: optional Codex model for `careful` profile.
- `OPENAI_API_KEY`: required only when `WSA_PLANNER=openai`.
- `OPENAI_MODEL`: model used for planning actions. Defaults to `gpt-5.2`.
- `OPENAI_MODEL_FAST`: optional OpenAI model for `fast` profile. Defaults to `OPENAI_MODEL`.
- `OPENAI_MODEL_CAREFUL`: optional OpenAI model for `careful` profile. Defaults to `OPENAI_MODEL`.
- `OLLAMA_BASE_URL`: local Ollama API URL. Defaults to `http://localhost:11434`.
- `OLLAMA_MODEL`: optional default Ollama vision model. Defaults to `qwen3-vl:8b` (about 6 GB, fits an 8 GB GPU). Use `qwen3-vl:4b` or `qwen3-vl:2b` on smaller GPUs.
- `OLLAMA_MODEL_FAST`: optional Ollama model for `fast` profile. Defaults to `OLLAMA_MODEL`.
- `OLLAMA_MODEL_CAREFUL`: optional Ollama model for `careful` profile. Defaults to `OLLAMA_MODEL`.
- `WSA_SCREENSHOT_MAX_WIDTH`: screenshots wider than this are scaled down before they go to the planner, and the planner's coordinates are scaled back up to the real screen. Smaller images cost fewer tokens and models downscale large ones anyway. Defaults to `1280`; `0` sends the full-size screenshot.
- `WSA_COORDINATES`: `auto`, `pixel`, or `norm1000`. How the Ollama model gives x,y. `auto` picks the 0-1000 grid for Qwen3-VL and UI-TARS models and screenshot pixels for others such as `qwen2.5vl`. Defaults to `auto`.
- `WSA_MAX_STEPS`: maximum actions per run. Defaults to `20`.
- `WSA_MAX_RUNTIME_SECONDS`: maximum runtime per run. Defaults to `900`.
- `WSA_ACTION_DELAY_SECONDS`: pause between local actions. Defaults to `0.2`.
- `WSA_RUNTIME_DIR`: runtime data directory. Defaults to `%USERPROFILE%\.windows-screen-agent`.

For long quiz pages, raise the limits and keep the fast profile:

```powershell
$env:WSA_MODE = "fast"
$env:WSA_MAX_STEPS = "80"
$env:WSA_MAX_RUNTIME_SECONDS = "900"
windows-screen-agent tray
```

Scroll actions turn the mouse wheel about one page at a time, at the screen centre or at the point the planner names. They do not use `PageDown`/`PageUp`, which would change a focused dropdown, text box or slider instead of scrolling the page. Repeated scroll actions are amplified to move farther before the next screenshot.

Planner backends may return up to 3 safe actions from one screenshot. This speeds up simple multiple-choice practice pages by allowing visible answer clicks, or answer-plus-next clicks, to run without another planner round.

## Safety Controls

- Stop file and emergency stop hotkey. A stop also interrupts a planner call that is still waiting for the model (Codex is killed; OpenAI/Ollama requests are abandoned), and each planner call is capped at 120 seconds.
- Coordinate bounds checks.
- Action allowlist.
- Maximum step and runtime limits.
- Logs redact API keys and bearer tokens.

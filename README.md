<p align="center">
  <img src="assets/Ruvi_AI_Logo.png" alt="Ruvi AI logo" width="144">
</p>

# Ruvi AI

**A Windows desktop assistant for turning voice and text into useful work.** Ruvi can inspect your screen, work with files and browser tabs, create editable documents, and run multi-step tasks. The project is building toward a personal second brain that remembers decisions and helps you build, analyze, and follow through.

**Status:** Active prototype · Windows 10/11 · Python 3.11 or 3.12

## What you can do

| Capability | Example request |
| --- | --- |
| Desktop and browser control | “Open Notepad” or “Open a browser tab and search for Python documentation.” |
| Screen and file analysis | “Explain what’s on my screen” or “Summarize this PDF.” |
| Document creation | “Create an editable Excel tracker for my project milestones.” |
| Website prototyping | “Build a landing page in my selected developer workspace.” |
| Multi-step work | “Research two approaches and save a comparison to a file.” |
| Personal context | “Remember that I prefer short status updates.” |
| Device control | Pair the [Android companion](ruvi-connect-android/) with the Windows gateway on your local network. |

Gemini Live powers voice and tool calls. A separate Gemini text route can answer when Live is unavailable, with OpenRouter as an optional text fallback. Website creation requires Developer Mode and a selected workspace folder. Browser, desktop, messaging, and device actions depend on the target app and local system state.

## Run on Windows

Open PowerShell and run the following from a folder where you want to clone the project. You’ll need Git, Python 3.11 or 3.12, and a [Gemini API key](https://aistudio.google.com/app/apikey).

```powershell
git clone https://github.com/Abhiramrushi/RUVI-AI-AGENTIC.git
cd RUVI-AI-AGENTIC
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
Copy-Item config/api_keys.example.json config/api_keys.json
notepad config/api_keys.json
```

If you use Python 3.11, replace `py -3.12` with `py -3.11`. Paste your Gemini key into `gemini_api_key`. If you have an [OpenRouter API key](https://openrouter.ai/keys), add it to `openrouter_api_key`, or leave that field empty.

```powershell
.\.venv\Scripts\python.exe main.py
```

Try **“Open Notepad”** to check Live tool routing. Keep the PowerShell window open during your first run so you can see connection and tool errors. Python imports and the startup animation can delay the dashboard. The shortcut launcher is `start_ruvi.vbs` once the environment is set up.

For the optional WebGL background, install `PyQt6-WebEngine` in the same environment. The hand-tracking panel can download its MediaPipe model when needed. See [Ruvi Connect](ruvi_connect/README.md) and the [Android build guide](ruvi-connect-android/README.md) for device setup.

## How Ruvi works

```text
Voice or text → Ruvi desktop → Gemini Live → dedicated tool → result
                                    └──→ task queue → planner → executor
Text fallback → Gemini text → OpenRouter when configured
Local state    → SQLite workspace store + JSON profile
Device actions → Ruvi Connect gateway → paired Android device
```

- [`main.py`](main.py) and [`ui.py`](ui.py) wire up the assistant, desktop interface, and audio session.
- [`agent/`](agent/) plans, queues, executes, and retries multi-step tasks. [`actions/`](actions/) contains the desktop, browser, and document tools.
- [`workspace_store.py`](workspace_store.py) stores conversations and overnight task records. [`memory/`](memory/) manages the profile used in conversation.
- [`dashboard/`](dashboard/), [`ruvi_connect/`](ruvi_connect/), and [`ruvi-connect-android/`](ruvi-connect-android/) contain the browser dashboard, device gateway, and Android companion.

## Current limits and roadmap

Ruvi can plan and run several steps, but long-running jobs and recovery still need work. The current executor does not independently verify every outcome, and the main task queue is held in memory. Review tool results before relying on them for external actions or unattended work.

The next milestones are **verified task outcomes and restart recovery**, **project memory with sources and corrections**, and **repeatable experiments with saved artifacts and results**.

Configuration and conversation data can be stored locally. Gemini and OpenRouter are cloud services. Depending on the tool, requests can send prompts, transcribed speech, screenshots, or file content to a provider. Keep `config/api_keys.json` and local state out of Git. See the [security policy](SECURITY.md).

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install pytest pytest-asyncio
.\.venv\Scripts\python.exe -m pytest -q tests
```

The suite covers screen handling, gesture utilities, device pairing and routing, and voice adapter behavior. Hardware and cloud-provider checks are separate from the automated suite.

## Attribution and license

Ruvi AI is an authorized adaptation of **Brahma-Echo**, originally created by **Suryaansh Tiwari**. The source is distributed under the applicable Brahma source-available terms and adaptation permission. See the [license](LICENSE), [adaptation notice](LICENSE-RUVI-ADAPTATION.md), and [branding notice](TRADEMARK.md).

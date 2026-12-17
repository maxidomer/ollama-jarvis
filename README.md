# Malahitt Jarvis

A local-first Windows AI agent with a custom HTML interface hosted inside a native WebView window. The interface has a live 3D status orb, a Claude-Code-style approval/question flow, workspace file browsing, voice input/output, and a system-tray lifecycle.

## Features

- Custom HTML/CSS/JavaScript interface in a native app window (no browser address bar or browser context menu).
- 3D animated orb with live idle, working, approval, stopped, and error states.
- Interactive clarification cards: the agent can ask the user a question and wait for an answer.
- Stop button for the active agent task. Cancellation is cooperative: it stops between model/tool steps; an already-running network request or shell process may finish before the stop takes effect.
- Minimize to the Windows system tray when the window is closed; tray menu can reopen or exit Jarvis.
- Ollama native API and OpenAI-compatible chat endpoints.
- Workspace-scoped file and directory tools: listing with sizes, directory trees, filename/content search, ranged text reads, file metadata, largest/recent files, workspace size statistics, SHA-256 checksums, and duplicate detection.
- File operations: create, append, copy, move/rename, and delete files; create directories; create and safely extract ZIP archives. Destructive or overwriting operations require approval.
- Read-only system tools for basic OS/CPU/disk information and a limited running-process list.
- PowerShell execution in the selected workspace with per-command approval; routine file tasks use dedicated tools instead.
- Voice input: record from the microphone and transcribe through OpenAI Speech-to-Text (gpt-transcribe).
- Voice output: Google Cloud Text-to-Speech with Russian Chirp 3 HD voices when configured; vendored pyttsx3 + Windows SAPI5 provides local offline voice output without a cloud key.
- Model URL, API key, model, workspace, step limit, timeout, and voice settings.
- Configuration stored locally under %APPDATA%\\MalahittJarvis.

## Requirements

- Windows 10/11, Python 3.13, Microsoft Edge WebView2 Runtime.
- Ollama or an OpenAI-compatible chat API.
- Cloud voice input: an OpenAI API key with Speech-to-Text access. The SpeechRecognition source and Vosk adapter are vendored; local offline recognition additionally requires the Vosk runtime and a downloaded language model.
- Optional cloud voice output: a Google Cloud project with Text-to-Speech API enabled and a valid API key. Billing and quotas may apply. Without it, Jarvis uses local Windows voices through SAPI5.

## Install and run

    git clone https://github.com/maxidomer/ollama-jarvis.git
    cd ollama-jarvis
    py -3.13 -m pip install -r requirements.txt
    ollama pull qwen3:8b
    py -3.13 main.py

In Settings, configure the chat provider and model. Voice keys are separate: OpenAI Speech API key for transcription; Google Cloud TTS API key for voice output. Without a cloud STT key, microphone transcription still requires a local recognition path and a supported audio format; the vendored SpeechRecognition adapters and Vosk runtime are provided for this purpose. Voice output works locally through Windows SAPI5 when no Google TTS key is configured.

## Interface

- Assistant: chat, 3D status orb, task activity, stop control, voice input, and interactive agent questions/approvals.
- Files: browse the configured workspace.
- Settings: chat provider, endpoint, API key, model, workspace, voice endpoints, and voice selection.
- System tray: closing the window hides Jarvis; use the tray icon's Exit command to stop the server and exit.

## Safety model

Jarvis does not execute arbitrary Python from model output. File operations are confined to the selected workspace. Overwriting, appending to existing files, moving, deleting, and archive extraction require approval. ZIP extraction rejects traversal paths, symlinks, and archives over the configured size/count limits. Workspace scans are capped to avoid unbounded traversal. PowerShell commands require per-command approval and some destructive command patterns are blocked. Review commands before approving them.

PowerShell is not a full operating-system sandbox. Do not approve commands you do not understand, and do not point the workspace at Windows or other system directories.

Voice recordings are sent to the configured transcription provider. Generated speech is sent to Google Cloud TTS when configured. Avoid sending confidential recordings or text to cloud services.

## Project layout

- main.py — application entry point.
- jarvis/config.py — local configuration.
- jarvis/providers.py — Ollama and OpenAI-compatible chat clients.
- jarvis/tools.py — workspace tools and safety checks.
- jarvis/agent.py — tool-calling loop and cooperative cancellation.
- jarvis/web_server.py — local HTTP API, speech endpoints, tray and WebView lifecycle.
- libs/ — vendored SpeechRecognition and pyttsx3 source, license texts, and third-party notices.
- web/index.html — complete frontend UI.
- tests/ — offline tests.

## Tests

    py -3.13 -m compileall -q main.py jarvis tests
    py -3.13 -m unittest discover -s tests -v

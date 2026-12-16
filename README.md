# Malahitt Jarvis

A local-first Windows desktop AI agent with a modern PySide6 glass-style interface. The model plans; Jarvis exposes bounded tools for workspace files and PowerShell, with explicit approval for destructive actions and terminal commands.

## Features

- Modern dark glass desktop UI built with PySide6.
- Ollama native API and OpenAI-compatible APIs (including OpenRouter and local compatible servers).
- Provider URL, API key, model selection, and model discovery in Settings.
- Tool-calling agent loop with a configurable step limit.
- Workspace-scoped file listing, reading, writing, searching, and directory creation.
- Built-in workspace file browser and quick open in Windows Explorer.
- PowerShell execution in the selected workspace, with per-command approval.
- Destructive file operations and terminal commands require approval; file paths cannot escape the workspace.
- Settings stored in the user's AppData directory, not in the repository.
- Python 3.13 compatible.

## Requirements

- Windows 10/11
- Python 3.13
- Ollama for local models, or an API endpoint compatible with OpenAI Chat Completions.

## Install and run

```powershell
git clone https://github.com/maxidomer/ollama-jarvis.git
cd ollama-jarvis
py -3.13 -m pip install -r requirements.txt
ollama pull qwen3:8b
py -3.13 main.py
```

In Settings, choose:
- Provider: `ollama`
- Base URL: `http://localhost:11434`
- Click **Get models** and choose a model.

For an OpenAI-compatible service, select `openai`, enter its base URL (usually ending in `/v1`), API key if required, and model name.

## Interface

- **Assistant** — chat, current model selector, agent activity and task approvals.
- **Files** — browse the configured workspace.
- **Capabilities** — overview of available tools and safety limits.
- **Settings** — provider, endpoint, API key, model, workspace, step limit and timeout.

## Safety model

Jarvis does not execute arbitrary Python from model output. The model can only request registered tools. File operations are confined to the selected workspace. PowerShell commands are shown for approval before execution, run with the workspace as their working directory, and have a timeout. Some destructive command patterns are blocked. Review commands before approving them.

PowerShell is not a full operating-system sandbox. Do not approve commands you do not understand, and do not point the workspace at Windows or other system directories.

## Project layout

- `main.py` — desktop entry point.
- `jarvis/config.py` — settings and persistent configuration.
- `jarvis/providers.py` — Ollama and OpenAI-compatible API clients.
- `jarvis/tools.py` — tool registry, workspace sandbox, and PowerShell guard.
- `jarvis/agent.py` — bounded plan/act/observe loop.
- `jarvis/qt_ui.py` — PySide6 glass-style desktop interface.
- `tests/` — offline tests (no model/API required).

## Tests

```powershell
py -3.13 -m unittest discover -s tests -v
```

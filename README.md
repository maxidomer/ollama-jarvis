# Malahitt Jarvis

A local-first Windows desktop AI agent. The model is the planner; Jarvis exposes bounded tools for workspace files and PowerShell, with explicit approval for terminal commands and destructive actions.

## Features

- Ollama native API and OpenAI-compatible APIs (including OpenRouter and local OpenAI-compatible servers).
- Provider URL, API key, model selection, and model discovery in Settings.
- Tool-calling agent loop with a configurable step limit.
- Workspace-scoped file listing, reading, writing, searching, and directory creation.
- PowerShell execution inside the selected workspace, with per-command approval.
- Destructive file operations and terminal commands require approval; paths cannot escape the workspace.
- Settings stored in the user's AppData directory, not in the repository.
- Python 3.13 compatible; core uses only the Python standard library.

## Requirements

- Windows 10/11
- Python 3.13
- Ollama (for local models), or an API endpoint compatible with OpenAI Chat Completions.

## Run

```powershell
py -3.13 main.py
```

For Ollama, start Ollama and pull a tool-capable model, for example:

```powershell
ollama pull qwen3:8b
```

Then open **Settings** in Jarvis:
- Provider: Ollama
- Base URL: `http://localhost:11434`
- Model: choose a model detected by **Refresh models**

For an OpenAI-compatible service, select **OpenAI-compatible**, enter its base URL (usually ending in `/v1`), API key if required, and model name.

## Safety model

Jarvis does not run arbitrary model output as Python. The model can only request registered tools. File operations are confined to the selected workspace. PowerShell commands are shown for approval before execution, run with the workspace as their working directory, and have a timeout. Clearly destructive command patterns are blocked. Review commands before approving them.

Do not point the workspace at your Windows, user-profile, or other system directories. Do not paste secrets into chat.

## Project layout

- `main.py` — desktop entry point.
- `jarvis/config.py` — settings and persistent configuration.
- `jarvis/providers.py` — Ollama and OpenAI-compatible API clients.
- `jarvis/tools.py` — tool registry, workspace sandbox, and PowerShell guard.
- `jarvis/agent.py` — bounded plan/act/observe loop.
- `jarvis/ui.py` — Tkinter desktop interface.
- `tests/` — offline tests (no model/API required).

## Tests

```powershell
py -3.13 -m unittest discover -s tests -v
```

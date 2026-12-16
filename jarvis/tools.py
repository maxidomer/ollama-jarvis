from __future__ import annotations

import fnmatch
import re
import subprocess
from pathlib import Path

MAX_READ_BYTES = 500_000
MAX_WRITE_BYTES = 500_000
MAX_SEARCH_RESULTS = 100

TOOLS = [
    {"type": "function", "function": {"name": "ask_user", "description": "Ask the user a clarification question and wait for their answer before continuing. Use when an important choice or missing requirement cannot be safely inferred.", "parameters": {"type": "object", "properties": {"question": {"type": "string"}, "options": {"type": "array", "items": {"type": "string"}}}, "required": ["question"]}}},
    {"type": "function", "function": {"name": "list_files", "description": "List files and folders inside the current workspace. Use a relative path; '.' means workspace root.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "read_file", "description": "Read a UTF-8 text file inside the workspace.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "write_file", "description": "Create or replace a UTF-8 text file inside the workspace. Replacing an existing file asks the user first.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "make_directory", "description": "Create a directory inside the workspace.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "search_files", "description": "Search text in workspace files. Optionally filter by a filename glob such as *.py.", "parameters": {"type": "object", "properties": {"query": {"type": "string"}, "glob": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "delete_file", "description": "Delete one file inside the workspace after explicit user approval. Does not delete folders.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "run_powershell", "description": "Run a PowerShell command with the workspace as the working directory. Every command requires user approval. Do not use for destructive system changes.", "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
]

# Block common destructive/system-wide command patterns even if the user approves.
_BLOCKED = [
    r"\b(format|diskpart|bcdedit|cipher\s+/w)\b",
    r"\b(shutdown|restart-computer|stop-computer)\b",
    r"\b(remove-item|del|erase|rd|rmdir)\b",
    r"\b(clear-disk|initialize-disk|remove-partition|remove-volume)\b",
    r"\b(invoke-expression|iex)\b",
    r"\b(reg\s+delete|sc\s+delete)\b",
    r"\b(set-executionpolicy)\b",
]


def _root(workspace: str | Path) -> Path:
    root = Path(workspace).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe_path(workspace: str | Path, relative: str) -> Path:
    root = _root(workspace)
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError("Путь выходит за пределы выбранной рабочей папки.") from exc
    return candidate


def _approved(approve, title: str, details: str) -> bool:
    if approve is None:
        return False
    return bool(approve(title, details))


def execute_tool(name: str, arguments: dict, workspace: str | Path, approve=None, ask=None) -> str:
    try:
        if name == "ask_user":
            if ask is None:
                return "Вопрос пользователю недоступен."
            question = str(arguments.get("question", "")).strip()[:2000]
            options = arguments.get("options", [])
            if not isinstance(options, list):
                options = []
            options = [str(x)[:120] for x in options[:6]]
            if not question:
                return "Вопрос пустой."
            return str(ask(question, options))
        if name == "list_files":
            folder = _safe_path(workspace, arguments["path"])
            if not folder.is_dir():
                return f"Это не папка: {arguments['path']}"
            entries = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            lines = [("[DIR] " if p.is_dir() else "[FILE] ") + p.name for p in entries[:300]]
            return "\n".join(lines) if lines else "Папка пуста."
        if name == "read_file":
            path = _safe_path(workspace, arguments["path"])
            if not path.is_file():
                return f"Файл не найден: {arguments['path']}"
            if path.stat().st_size > MAX_READ_BYTES:
                return "Файл слишком большой для чтения целиком (лимит 500 КБ)."
            return path.read_text(encoding="utf-8")
        if name == "write_file":
            path = _safe_path(workspace, arguments["path"])
            content = str(arguments["content"])
            if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
                return "Текст слишком большой (лимит 500 КБ)."
            if path.exists() and not _approved(approve, "Разрешить перезапись файла?", str(path)):
                return "Отменено пользователем: файл не изменён."
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(path.suffix + ".jarvis-tmp")
            temp.write_text(content, encoding="utf-8")
            temp.replace(path)
            return f"Файл сохранён: {path.relative_to(_root(workspace))}"
        if name == "make_directory":
            path = _safe_path(workspace, arguments["path"])
            path.mkdir(parents=True, exist_ok=True)
            return f"Папка создана: {path.relative_to(_root(workspace))}"
        if name == "search_files":
            query = str(arguments["query"]).casefold()
            pattern = str(arguments.get("glob", "*"))
            root = _root(workspace)
            matches = []
            for path in root.rglob("*"):
                if not path.is_file() or not fnmatch.fnmatch(path.name, pattern):
                    continue
                try:
                    if path.stat().st_size > MAX_READ_BYTES:
                        continue
                    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                        if query in line.casefold():
                            matches.append(f"{path.relative_to(root)}:{line_no}: {line[:240]}")
                            if len(matches) >= MAX_SEARCH_RESULTS:
                                return "\n".join(matches) + "\nДостигнут лимит результатов."
                except (OSError, UnicodeError):
                    continue
            return "\n".join(matches) if matches else "Совпадений не найдено."
        if name == "delete_file":
            path = _safe_path(workspace, arguments["path"])
            if not path.is_file():
                return "Файл не найден (папки этим инструментом не удаляются)."
            if not _approved(approve, "Подтвердить удаление файла?", str(path)):
                return "Удаление отменено пользователем."
            path.unlink()
            return f"Файл удалён: {path.relative_to(_root(workspace))}"
        if name == "run_powershell":
            command = str(arguments["command"]).strip()
            if not command:
                return "Пустая команда."
            if len(command) > 4000:
                return "Команда слишком длинная (лимит 4000 символов)."
            for expression in _BLOCKED:
                if re.search(expression, command, flags=re.IGNORECASE):
                    return "Команда заблокирована встроенной защитой как потенциально опасная."
            root = _root(workspace)
            if not _approved(approve, "Разрешить выполнение PowerShell?", command):
                return "Выполнение отменено пользователем."
            completed = subprocess.run(
                ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            output = (completed.stdout or "") + (("\nSTDERR:\n" + completed.stderr) if completed.stderr else "")
            output = output.strip()[:12000]
            return f"Exit code: {completed.returncode}\n{output or '(нет вывода)'}"
        return f"Неизвестный инструмент: {name}"
    except subprocess.TimeoutExpired:
        return "Команда остановлена: превышен лимит времени 30 секунд."
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return f"Ошибка инструмента: {exc}"

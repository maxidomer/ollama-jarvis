from __future__ import annotations

import csv
import fnmatch
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import zipfile
from datetime import datetime
from io import StringIO
from pathlib import Path, PurePosixPath

MAX_READ_BYTES = 500_000
MAX_WRITE_BYTES = 500_000
MAX_SEARCH_RESULTS = 100
MAX_SCAN_FILES = 20_000
MAX_ARCHIVE_FILES = 1_000
MAX_EXTRACT_BYTES = 250 * 1024 * 1024


def _function(name, description, properties=None, required=None):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties or {}, "required": required or []},
    }}


def _string(description):
    return {"type": "string", "description": description}


def _integer(description, minimum=1, maximum=100):
    return {"type": "integer", "minimum": minimum, "maximum": maximum, "description": description}


TOOLS = [
    _function("ask_user", "Ask the user a clarification question and wait for their answer.", {
        "question": _string("Question for the user."),
        "options": {"type": "array", "items": _string("Answer option."), "maxItems": 6},
    }, ["question"]),
    _function("list_files", "List files and folders in a workspace directory, including file sizes.", {
        "path": _string("Relative directory path; '.' is the workspace root."),
    }, ["path"]),
    _function("directory_tree", "Show a compact recursive directory tree. Limited depth and number of entries.", {
        "path": _string("Relative directory path."), "max_depth": _integer("Maximum tree depth.", 1, 6),
    }, ["path"]),
    _function("read_file", "Read a UTF-8 text file inside the workspace (maximum 500 KB).", {
        "path": _string("Relative file path."),
    }, ["path"]),
    _function("read_file_range", "Read selected lines from a UTF-8 text file.", {
        "path": _string("Relative file path."), "start_line": _integer("First line, starting at 1.", 1, 10_000_000),
        "end_line": _integer("Last line, inclusive.", 1, 10_000_000),
    }, ["path", "start_line", "end_line"]),
    _function("write_file", "Create or replace a UTF-8 text file inside the workspace. Replacing an existing file asks for approval.", {
        "path": _string("Relative file path."), "content": _string("Complete UTF-8 file content."),
    }, ["path", "content"]),
    _function("append_file", "Append text to a workspace file. Existing-file changes require approval.", {
        "path": _string("Relative file path."), "content": _string("Text to append."),
    }, ["path", "content"]),
    _function("make_directory", "Create a directory inside the workspace.", {
        "path": _string("Relative directory path."),
    }, ["path"]),
    _function("find_files", "Find workspace files by filename glob, such as '*.py' or '*config*'.", {
        "path": _string("Directory to search."), "pattern": _string("Filename glob pattern."),
        "recursive": {"type": "boolean", "description": "Search subdirectories."},
    }, ["path", "pattern"]),
    _function("search_files", "Search text in workspace files. Optionally filter by filename glob.", {
        "query": _string("Text to search for."), "glob": _string("Optional filename glob, such as '*.py'."),
    }, ["query"]),
    _function("get_largest_files", "Find the largest files in a workspace directory, optionally recursively. Reports human-readable and exact byte sizes.", {
        "path": _string("Directory to scan."), "count": _integer("Number of files to return.", 1, 50),
        "recursive": {"type": "boolean", "description": "Include subdirectories."},
    }, ["path"]),
    _function("get_workspace_stats", "Calculate file count, directory count, and total size for a workspace directory.", {
        "path": _string("Directory to scan."),
    }, ["path"]),
    _function("get_file_info", "Get file or directory metadata: size, extension, timestamps, and type.", {
        "path": _string("Relative file or directory path."),
    }, ["path"]),
    _function("get_recent_files", "List recently modified files in the workspace.", {
        "path": _string("Directory to scan."), "count": _integer("Number of results.", 1, 50),
    }, ["path"]),
    _function("calculate_file_hash", "Calculate a SHA-256 checksum for a workspace file.", {
        "path": _string("Relative file path."),
    }, ["path"]),
    _function("find_duplicate_files", "Find duplicate workspace files by exact size and SHA-256.", {
        "path": _string("Directory to scan."),
    }, ["path"]),
    _function("copy_file", "Copy one workspace file to another workspace path. Overwriting asks for approval.", {
        "source": _string("Relative source file path."), "destination": _string("Relative destination file path."),
    }, ["source", "destination"]),
    _function("move_file", "Move or rename one workspace file. Always asks for user approval.", {
        "source": _string("Relative source file path."), "destination": _string("Relative destination file path."),
    }, ["source", "destination"]),
    _function("delete_file", "Delete one file inside the workspace after explicit user approval. Does not delete folders.", {
        "path": _string("Relative file path."),
    }, ["path"]),
    _function("create_zip", "Create a ZIP archive from a workspace directory. Replacing an archive asks for approval.", {
        "source": _string("Relative source directory."), "destination": _string("Relative path for resulting .zip file."),
    }, ["source", "destination"]),
    _function("extract_zip", "Extract a ZIP archive after approval. Rejects path traversal, symlinks, and oversized archives.", {
        "source": _string("Relative path to a ZIP file."), "destination": _string("Relative destination directory."),
    }, ["source", "destination"]),
    _function("get_system_info", "Get basic operating-system, Python, CPU-count, and workspace-drive free-space information. Does not expose environment variables or secrets."),
    _function("get_running_processes", "List running process names and process IDs using a fixed read-only OS command. Does not launch or terminate processes.", {
        "count": _integer("Maximum number of process rows.", 1, 100),
    }),
    _function("run_powershell", "Run a PowerShell command in the workspace. Every command requires user approval and built-in blocked patterns remain enforced.", {
        "command": _string("PowerShell command."),
    }, ["command"]),
]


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
    candidate = (root / str(relative or ".")).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError("Путь выходит за пределы выбранной рабочей папки.") from exc
    return candidate


def _approved(approve, title: str, details: str) -> bool:
    return bool(approve and approve(title, details))


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def _walk_files(folder: Path, recursive=True, limit=MAX_SCAN_FILES):
    found = []
    if not folder.is_dir():
        raise ValueError(f"Это не папка: {folder}")
    if recursive:
        for current, dirs, files in os.walk(folder, followlinks=False):
            current_path = Path(current)
            dirs[:] = [name for name in dirs if not (current_path / name).is_symlink()]
            for name in files:
                item = current_path / name
                try:
                    if item.is_file() and not item.is_symlink():
                        found.append(item)
                        if len(found) >= limit:
                            return found
                except OSError:
                    continue
    else:
        for item in folder.iterdir():
            try:
                if item.is_file() and not item.is_symlink():
                    found.append(item)
                    if len(found) >= limit:
                        break
            except OSError:
                continue
    return found


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def execute_tool(name: str, arguments: dict, workspace: str | Path, approve=None, ask=None) -> str:
    try:
        root = _root(workspace)

        if name == "ask_user":
            if ask is None:
                return "Вопрос пользователю недоступен."
            question = str(arguments.get("question", "")).strip()[:2000]
            options = arguments.get("options", [])
            if not isinstance(options, list):
                options = []
            options = [str(x)[:120] for x in options[:6]]
            return str(ask(question, options)) if question else "Вопрос пустой."

        if name == "list_files":
            folder = _safe_path(root, arguments["path"])
            if not folder.is_dir():
                return f"Это не папка: {arguments['path']}"
            rows = []
            for item in sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold()))[:300]:
                try:
                    if item.is_symlink():
                        rows.append(f"[LINK] {item.name}")
                    elif item.is_dir():
                        rows.append(f"[DIR]  {item.name}/")
                    else:
                        size = item.stat().st_size
                        rows.append(f"[FILE] {item.name} — {_human_size(size)} ({size} bytes)")
                except OSError:
                    continue
            return "\n".join(rows) if rows else "Папка пуста."

        if name == "directory_tree":
            folder = _safe_path(root, arguments["path"])
            if not folder.is_dir():
                return "Папка не найдена."
            max_depth = max(1, min(int(arguments.get("max_depth", 3)), 6))
            rows, seen = [], 0
            for current, dirs, files in os.walk(folder, followlinks=False):
                current_path = Path(current)
                depth = len(current_path.relative_to(folder).parts)
                dirs[:] = sorted(d for d in dirs if not (current_path / d).is_symlink())
                if depth >= max_depth:
                    dirs[:] = []
                for entry in sorted(dirs) + sorted(files):
                    item = current_path / entry
                    rows.append("  " * depth + entry + ("/" if item.is_dir() else ""))
                    seen += 1
                    if seen >= 300:
                        rows.append("… достигнут лимит 300 элементов")
                        return "\n".join(rows)
            return "\n".join(rows) if rows else "Папка пуста."

        if name == "read_file":
            path = _safe_path(root, arguments["path"])
            if not path.is_file():
                return f"Файл не найден: {arguments['path']}"
            if path.stat().st_size > MAX_READ_BYTES:
                return "Файл слишком большой для чтения целиком (лимит 500 КБ). Используй read_file_range."
            return path.read_text(encoding="utf-8")

        if name == "read_file_range":
            path = _safe_path(root, arguments["path"])
            start = max(1, int(arguments["start_line"]))
            end = max(start, min(int(arguments["end_line"]), start + 999))
            if not path.is_file():
                return "Файл не найден."
            if path.stat().st_size > 5 * 1024 * 1024:
                return "Файл превышает лимит 5 МБ для чтения строк."
            with path.open("r", encoding="utf-8") as stream:
                selected = [f"{number}: {line.rstrip()}" for number, line in enumerate(stream, 1)
                            if start <= number <= end]
            return "\n".join(selected) if selected else "Указанный диапазон строк пуст."

        if name == "write_file":
            path = _safe_path(root, arguments["path"])
            content = str(arguments["content"])
            if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
                return "Текст слишком большой (лимит 500 КБ)."
            if path.exists() and not _approved(approve, "Разрешить перезапись файла?", str(path)):
                return "Отменено пользователем: файл не изменён."
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_name(path.name + ".jarvis-tmp")
            temp.write_text(content, encoding="utf-8")
            temp.replace(path)
            return f"Файл сохранён: {path.relative_to(root)}"

        if name == "append_file":
            path = _safe_path(root, arguments["path"])
            content = str(arguments["content"])
            if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
                return "Добавляемый текст слишком большой (лимит 500 КБ)."
            if path.exists() and not _approved(approve, "Разрешить добавление текста в файл?", str(path)):
                return "Изменение отменено пользователем."
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8", newline="") as stream:
                stream.write(content)
            return f"Текст добавлен: {path.relative_to(root)}"

        if name == "make_directory":
            path = _safe_path(root, arguments["path"])
            path.mkdir(parents=True, exist_ok=True)
            return f"Папка создана: {path.relative_to(root)}"

        if name == "find_files":
            folder = _safe_path(root, arguments["path"])
            pattern = str(arguments.get("pattern", "*"))[:200]
            candidates = _walk_files(folder, recursive=bool(arguments.get("recursive", True)))
            matches = [p for p in candidates if fnmatch.fnmatch(p.name.casefold(), pattern.casefold())]
            rows = [f"{p.relative_to(root)} — {_human_size(p.stat().st_size)}" for p in matches[:200]]
            if len(candidates) >= MAX_SCAN_FILES:
                rows.append(f"Внимание: сканирование ограничено {MAX_SCAN_FILES} файлами.")
            return "\n".join(rows) if rows else "Файлы не найдены."

        if name == "search_files":
            query = str(arguments["query"]).casefold()
            pattern = str(arguments.get("glob", "*"))
            matches = []
            for path in _walk_files(root):
                if not fnmatch.fnmatch(path.name, pattern):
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

        if name == "get_largest_files":
            folder = _safe_path(root, arguments["path"])
            count = max(1, min(int(arguments.get("count", 20)), 50))
            files = _walk_files(folder, recursive=bool(arguments.get("recursive", True)))
            sized = []
            for path in files:
                try:
                    sized.append((path.stat().st_size, path))
                except OSError:
                    continue
            sized.sort(key=lambda pair: pair[0], reverse=True)
            rows = [f"{i}. {path.relative_to(root)} — {_human_size(size)} ({size:,} bytes)"
                    for i, (size, path) in enumerate(sized[:count], 1)]
            if len(files) >= MAX_SCAN_FILES:
                rows.append(f"Внимание: сканирование ограничено {MAX_SCAN_FILES} файлами.")
            return "\n".join(rows) if rows else "Файлы не найдены."

        if name == "get_workspace_stats":
            folder = _safe_path(root, arguments["path"])
            files = _walk_files(folder)
            total = sum(p.stat().st_size for p in files if p.exists())
            directories = sum(1 for current, dirs, _ in os.walk(folder, followlinks=False)
                              for d in dirs if not (Path(current) / d).is_symlink())
            return json.dumps({"path": str(folder.relative_to(root)), "files": len(files),
                               "directories": directories, "total_bytes": total,
                               "total_size": _human_size(total), "scan_limit": MAX_SCAN_FILES},
                              ensure_ascii=False, indent=2)

        if name == "get_file_info":
            path = _safe_path(root, arguments["path"])
            if not path.exists():
                return "Файл или папка не найдены."
            stat = path.stat()
            result = {"path": str(path.relative_to(root)), "type": "directory" if path.is_dir() else "file",
                      "size_bytes": stat.st_size if path.is_file() else None,
                      "size": _human_size(stat.st_size) if path.is_file() else None,
                      "extension": path.suffix.lower() if path.is_file() else None,
                      "modified": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds"),
                      "created_or_changed": datetime.fromtimestamp(stat.st_ctime).astimezone().isoformat(timespec="seconds")}
            return json.dumps(result, ensure_ascii=False, indent=2)

        if name == "get_recent_files":
            folder = _safe_path(root, arguments["path"])
            count = max(1, min(int(arguments.get("count", 20)), 50))
            rows = []
            for path in _walk_files(folder):
                try:
                    stat = path.stat()
                    rows.append((stat.st_mtime, path, stat.st_size))
                except OSError:
                    continue
            rows.sort(key=lambda item: item[0], reverse=True)
            return "\n".join(f"{datetime.fromtimestamp(ts).astimezone().isoformat(timespec='minutes')} — "
                              f"{path.relative_to(root)} ({_human_size(size)})"
                              for ts, path, size in rows[:count]) or "Файлы не найдены."

        if name == "calculate_file_hash":
            path = _safe_path(root, arguments["path"])
            if not path.is_file():
                return "Файл не найден."
            return f"SHA-256 {path.relative_to(root)}: {_sha256(path)}"

        if name == "find_duplicate_files":
            folder = _safe_path(root, arguments["path"])
            groups = {}
            for path in _walk_files(folder):
                try:
                    size = path.stat().st_size
                    if size:
                        groups.setdefault(size, []).append(path)
                except OSError:
                    continue
            duplicates = []
            for size, same_size in groups.items():
                if len(same_size) < 2:
                    continue
                hashes = {}
                for path in same_size:
                    try:
                        hashes.setdefault(_sha256(path), []).append(path)
                    except OSError:
                        continue
                for digest, paths in hashes.items():
                    if len(paths) > 1:
                        duplicates.append(f"{_human_size(size)} · SHA-256 {digest[:16]}\n" +
                                          "\n".join(f"  {p.relative_to(root)}" for p in paths))
            return "\n\n".join(duplicates) if duplicates else "Одинаковые файлы не найдены."

        if name in ("copy_file", "move_file"):
            source = _safe_path(root, arguments["source"])
            destination = _safe_path(root, arguments["destination"])
            if not source.is_file():
                return "Исходный файл не найден."
            if source == destination:
                return "Источник и назначение совпадают."
            if name == "move_file" and not _approved(
                    approve, "Разрешить перемещение или переименование файла?",
                    f"{source.relative_to(root)} → {destination.relative_to(root)}"):
                return "Перемещение отменено пользователем."
            if destination.exists() and not _approved(
                    approve, "Разрешить замену существующего файла?", str(destination)):
                return "Операция отменена: файл назначения не изменён."
            destination.parent.mkdir(parents=True, exist_ok=True)
            if name == "copy_file":
                shutil.copy2(source, destination)
                return f"Файл скопирован: {source.relative_to(root)} → {destination.relative_to(root)}"
            shutil.move(str(source), str(destination))
            return f"Файл перемещён: {source.relative_to(root)} → {destination.relative_to(root)}"

        if name == "delete_file":
            path = _safe_path(root, arguments["path"])
            if not path.is_file():
                return "Файл не найден (папки этим инструментом не удаляются)."
            if not _approved(approve, "Подтвердить удаление файла?", str(path)):
                return "Удаление отменено пользователем."
            path.unlink()
            return f"Файл удалён: {path.relative_to(root)}"

        if name == "create_zip":
            source = _safe_path(root, arguments["source"])
            destination = _safe_path(root, arguments["destination"])
            if not source.is_dir():
                return "Исходная папка не найдена."
            if destination.suffix.lower() != ".zip":
                return "Укажи путь архива с расширением .zip."
            if destination.exists() and not _approved(approve, "Разрешить замену ZIP-архива?", str(destination)):
                return "Создание архива отменено."
            destination.parent.mkdir(parents=True, exist_ok=True)
            count = 0
            with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for path in _walk_files(source):
                    if path.resolve() == destination.resolve():
                        continue
                    archive.write(path, path.relative_to(source).as_posix())
                    count += 1
            return f"Создан архив {destination.relative_to(root)}; файлов: {count}; размер: {_human_size(destination.stat().st_size)}"

        if name == "extract_zip":
            source = _safe_path(root, arguments["source"])
            destination = _safe_path(root, arguments["destination"])
            if not source.is_file() or not zipfile.is_zipfile(source):
                return "ZIP-архив не найден или повреждён."
            with zipfile.ZipFile(source) as archive:
                members = archive.infolist()
                if len(members) > MAX_ARCHIVE_FILES:
                    return f"В архиве слишком много элементов (лимит {MAX_ARCHIVE_FILES})."
                total = sum(member.file_size for member in members)
                if total > MAX_EXTRACT_BYTES:
                    return "Распакованный архив превышает лимит 250 МБ."
                for member in members:
                    safe_name = member.filename.replace("\\\\", "/")
                    posix = PurePosixPath(safe_name)
                    if safe_name.startswith("/") or posix.is_absolute() or ".." in posix.parts or (posix.parts and ":" in posix.parts[0]):
                        return "Архив содержит небезопасный путь; распаковка заблокирована."
                    mode = (member.external_attr >> 16) & 0xFFFF
                    if mode and (mode & 0o170000) == 0o120000:
                        return "Архив содержит символическую ссылку; распаковка заблокирована."
                if not _approved(approve, "Разрешить распаковку архива?",
                                 f"{source.relative_to(root)} → {destination.relative_to(root)} ({len(members)} элементов, {_human_size(total)})"):
                    return "Распаковка отменена пользователем."
                destination.mkdir(parents=True, exist_ok=True)
                for member in members:
                    target = (destination / Path(*PurePosixPath(member.filename.replace("\\\\", "/")).parts)).resolve()
                    try:
                        target.relative_to(destination.resolve())
                    except ValueError:
                        return "Обнаружен выход за пределы папки назначения; распаковка остановлена."
                archive.extractall(destination)
            return f"Архив распакован в {destination.relative_to(root)}; элементов: {len(members)}."

        if name == "get_system_info":
            usage = shutil.disk_usage(root)
            info = {"os": platform.platform(), "system": platform.system(),
                    "release": platform.release(), "architecture": platform.machine(),
                    "python": platform.python_version(), "logical_cpu_count": os.cpu_count(),
                    "workspace_drive_total": _human_size(usage.total),
                    "workspace_drive_free": _human_size(usage.free), "workspace": str(root)}
            return json.dumps(info, ensure_ascii=False, indent=2)

        if name == "get_running_processes":
            count = max(1, min(int(arguments.get("count", 30)), 100))
            if os.name == "nt":
                completed = subprocess.run(["tasklist.exe", "/FO", "CSV", "/NH"],
                                           capture_output=True, text=True, encoding="utf-8",
                                           errors="replace", timeout=10,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                rows = list(csv.reader(StringIO(completed.stdout)))
                output = [f"{row[0]} · PID {row[1]}" for row in rows if len(row) >= 2][:count]
            else:
                completed = subprocess.run(["ps", "-eo", "pid=,comm="], capture_output=True,
                                           text=True, encoding="utf-8", errors="replace", timeout=10)
                output = completed.stdout.splitlines()[:count]
            return "\n".join(output) if output else "Список процессов пуст или недоступен."

        if name == "run_powershell":
            command = str(arguments["command"]).strip()
            if not command:
                return "Пустая команда."
            if len(command) > 4000:
                return "Команда слишком длинная (лимит 4000 символов)."
            for expression in _BLOCKED:
                if re.search(expression, command, flags=re.IGNORECASE):
                    return "Команда заблокирована встроенной защитой как потенциально опасная."
            if os.name != "nt":
                return "PowerShell-инструмент доступен только в Windows."
            if not _approved(approve, "Разрешить выполнение PowerShell?", command):
                return "Выполнение отменено пользователем."
            completed = subprocess.run(
                ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
                cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            output = (completed.stdout or "") + (("\nSTDERR:\n" + completed.stderr) if completed.stderr else "")
            return f"Exit code: {completed.returncode}\n{output.strip()[:12000] or '(нет вывода)'}"

        return f"Неизвестный инструмент: {name}"
    except subprocess.TimeoutExpired:
        return "Команда остановлена: превышен лимит времени."
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as exc:
        return f"Ошибка инструмента: {exc}"

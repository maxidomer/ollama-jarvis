from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import uuid
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .agent import Agent
from .config import ensure_workspace, save_config
from .providers import ModelProvider


class JarvisState:
    def __init__(self, config):
        self.config = config
        self.lock = threading.RLock()
        self.history = []
        self.events = deque(maxlen=240)
        self.sequence = 0
        self.busy = False
        self.status = "Готов"
        self.pending = None
        self.add_event("system", "Jarvis готов. Напиши задачу или используй голосовой ввод.")

    def add_event(self, kind, text, extra=None):
        with self.lock:
            self.sequence += 1
            item = {"id": self.sequence, "type": kind, "text": text, "time": time.time()}
            if extra:
                item.update(extra)
            self.events.append(item)
            if kind == "status":
                self.status = text

    def snapshot(self, since=0):
        with self.lock:
            return {
                "busy": self.busy, "status": self.status, "sequence": self.sequence,
                "events": [x for x in self.events if x["id"] > since],
                "pending": None if not self.pending else {
                    "id": self.pending["id"], "title": self.pending["title"],
                    "details": self.pending["details"], "kind": self.pending["kind"]},
                "config": {k: self.config.get(k) for k in
                    ("provider", "base_url", "model", "workspace", "max_steps", "request_timeout")},
                "has_api_key": bool(self.config.get("api_key"))
            }

    def approval(self, title, details):
        event, result = threading.Event(), {"ok": False}
        request_id = uuid.uuid4().hex
        with self.lock:
            self.pending = {"id": request_id, "title": title, "details": details,
                            "kind": "permission", "event": event, "result": result}
        self.add_event("approval", title, {"approval_id": request_id, "details": details})
        self.add_event("status", "Ожидает разрешения")
        answered = event.wait(300)
        with self.lock:
            if self.pending and self.pending["id"] == request_id:
                self.pending = None
        return bool(answered and result["ok"])

    def start_task(self, prompt):
        with self.lock:
            if self.busy:
                raise RuntimeError("Jarvis уже выполняет задачу.")
            self.busy = True
        self.add_event("user", prompt)
        self.add_event("status", "Анализирую задачу…")

        def run():
            try:
                answer, history = Agent(self.config, self.approval).run(
                    prompt, self.history, on_step=lambda s: self.add_event("status", str(s)))
                with self.lock:
                    self.history = history
                self.add_event("assistant", answer)
                self.add_event("status", "Готов")
            except Exception as exc:
                self.add_event("error", f"{type(exc).__name__}: {exc}")
                self.add_event("status", "Ошибка")
            finally:
                with self.lock:
                    self.busy = False

        threading.Thread(target=run, name="JarvisAgent", daemon=True).start()

    def answer_approval(self, request_id, approved):
        with self.lock:
            pending = self.pending
            if not pending or pending["id"] != request_id:
                return False
            pending["result"]["ok"] = bool(approved)
            pending["event"].set()
        self.add_event("status", "Разрешение получено" if approved else "Действие отклонено")
        return True

    def files(self, relative="."):
        root = ensure_workspace(self.config).resolve()
        target = (root / relative).resolve()
        target.relative_to(root)
        if not target.is_dir():
            raise ValueError("Это не папка.")
        rows = []
        for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold()))[:300]:
            try:
                rows.append({"name": item.name, "path": item.relative_to(root).as_posix(),
                             "directory": item.is_dir(), "size": item.stat().st_size if item.is_file() else 0})
            except OSError:
                continue
        return {"root": str(root), "path": relative, "items": rows}


class Handler(BaseHTTPRequestHandler):
    state = None

    def log_message(self, fmt, *args):
        pass

    def send_json(self, payload, status=200):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def read_json(self):
        size = min(int(self.headers.get("Content-Length", "0")), 1_000_000)
        value = json.loads((self.rfile.read(size) if size else b"{}").decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Ожидался JSON-объект.")
        return value

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            page = Path(__file__).resolve().parent.parent / "web" / "index.html"
            try:
                data = page.read_bytes()
            except OSError:
                self.send_error(404, "web/index.html not found")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        try:
            q = parse_qs(parsed.query)
            if parsed.path == "/api/state":
                self.send_json(self.state.snapshot(int(q.get("since", ["0"])[0])))
            elif parsed.path == "/api/models":
                self.send_json({"models": ModelProvider(self.state.config).list_models()})
            elif parsed.path == "/api/files":
                self.send_json(self.state.files(q.get("path", ["."])[0]))
            elif parsed.path == "/api/health":
                self.send_json({"ok": True})
            else:
                self.send_error(404)
        except Exception as exc:
            self.send_json({"error": str(exc)}, 400)

    def do_POST(self):
        try:
            body, path = self.read_json(), urlparse(self.path).path
            if path == "/api/chat":
                prompt = str(body.get("message", "")).strip()
                if not prompt or len(prompt) > 20_000:
                    raise ValueError("Сообщение пустое или слишком длинное.")
                self.state.start_task(prompt)
                self.send_json({"ok": True}, 202)
            elif path == "/api/approve":
                ok = self.state.answer_approval(str(body.get("id", "")), body.get("approved") is True)
                self.send_json({"ok": ok}, 200 if ok else 404)
            elif path == "/api/settings":
                current = self.state.config.copy()
                for key in ("provider", "base_url", "api_key", "model", "workspace",
                            "max_steps", "request_timeout"):
                    if key in body:
                        current[key] = body[key]
                if current["provider"] not in ("ollama", "openai"):
                    raise ValueError("Неизвестный провайдер.")
                if not str(current["base_url"]).startswith(("http://", "https://")):
                    raise ValueError("URL должен начинаться с http:// или https://")
                current["max_steps"] = max(1, min(int(current["max_steps"]), 16))
                current["request_timeout"] = max(10, min(int(current["request_timeout"]), 600))
                current["workspace"] = str(ensure_workspace(current))
                save_config(current)
                self.state.config = current
                self.state.add_event("system", "Настройки сохранены.")
                self.send_json({"ok": True, "config": self.state.snapshot()["config"]})
            elif path == "/api/clear":
                with self.state.lock:
                    if self.state.busy:
                        raise ValueError("Задача ещё выполняется.")
                    self.state.history = []
                self.state.add_event("system", "Контекст диалога очищен.")
                self.send_json({"ok": True})
            else:
                self.send_error(404)
        except Exception as exc:
            self.send_json({"error": str(exc)}, 400)


def run_app(config):
    ensure_workspace(config)
    state = JarvisState(config)
    Handler.state = state
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    host, port = server.server_address
    url = f"http://{host}:{port}/"
    print(f"Malahitt Jarvis: {url}")
    print("Окно браузера можно закрыть; для остановки сервера нажми Ctrl+C в терминале.")
    candidates = [
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Edge/Application/msedge.exe",
    ]
    edge = next((p for p in candidates if p.is_file()), None)
    if edge:
        try:
            subprocess.Popen([str(edge), f"--app={url}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            webbrowser.open(url)
    else:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
    return 0

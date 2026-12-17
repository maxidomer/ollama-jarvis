from __future__ import annotations

import base64
import json
import io
import os
import subprocess
import threading
import time
import uuid
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys


# Load vendored voice libraries from the repository's libs directory.
_LIBS_DIR = Path(__file__).resolve().parent.parent / "libs"
if str(_LIBS_DIR) not in sys.path:
    sys.path.insert(0, str(_LIBS_DIR))
from urllib.parse import parse_qs, urlparse

from .agent import Agent, TaskCancelled
from .config import ensure_workspace, save_config
from .providers import ModelProvider


class JarvisState:
    def __init__(self, config):
        self.config = config
        self.lock = threading.RLock()
        self.history = []
        self.events = deque(maxlen=400)
        self.sequence = 0
        self.busy = False
        self.status = "Готов"
        self.pending = None
        self.cancel_event = None
        self.add_event("system", "Jarvis готов. Можно писать или говорить.")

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
                    "details": self.pending["details"], "kind": self.pending["kind"],
                    "options": self.pending.get("options", [])},
                "config": {k: self.config.get(k) for k in
                    ("provider", "base_url", "model", "workspace", "max_steps", "request_timeout",
                     "speech_base_url", "speech_stt_model", "speech_voice")},
                "has_api_key": bool(self.config.get("api_key")),
                "has_speech_api_key": bool(self.config.get("speech_api_key")),
                "has_google_tts_key": bool(self.config.get("google_tts_api_key")),
            }

    def approval(self, title, details):
        event, result = threading.Event(), {"ok": False}
        request_id = uuid.uuid4().hex
        with self.lock:
            self.pending = {"id": request_id, "title": title, "details": details,
                            "kind": "permission", "event": event, "result": result}
        self.add_event("approval", title, {"approval_id": request_id, "details": details})
        self.add_event("status", "Ожидает вашего решения")
        answered = event.wait(300)
        with self.lock:
            if self.pending and self.pending["id"] == request_id:
                self.pending = None
        return bool(answered and result["ok"])

    def ask_user(self, question, options):
        event, result = threading.Event(), {"answer": ""}
        request_id = uuid.uuid4().hex
        with self.lock:
            self.pending = {"id": request_id, "title": question, "details": "",
                            "kind": "question", "options": options, "event": event, "result": result}
        self.add_event("question", question, {"question_id": request_id, "options": options})
        self.add_event("status", "Жду ваш ответ")
        answered = event.wait(300)
        with self.lock:
            if self.pending and self.pending["id"] == request_id:
                self.pending = None
        return result["answer"] if answered and result["answer"] else "Пользователь не ответил на уточняющий вопрос."

    def answer_question(self, request_id, answer):
        with self.lock:
            pending = self.pending
            if not pending or pending["id"] != request_id or pending["kind"] != "question":
                return False
            pending["result"]["answer"] = str(answer).strip()[:2000]
            pending["event"].set()
        self.add_event("status", "Ответ получен")
        return True

    def start_task(self, prompt):
        with self.lock:
            if self.busy:
                raise RuntimeError("Jarvis уже выполняет задачу.")
            self.busy = True
            self.cancel_event = threading.Event()
            cancel_event = self.cancel_event
        self.add_event("user", prompt)
        self.add_event("status", "Разбираю задачу")

        def run():
            try:
                answer, history = Agent(self.config, self.approval, self.ask_user).run(
                    prompt, self.history, on_step=lambda s: self.add_event("status", str(s)),
                    cancel_event=cancel_event)
                with self.lock:
                    self.history = history
                self.add_event("assistant", answer)
                self.add_event("status", "Готов")
            except TaskCancelled:
                self.add_event("system", "Задача остановлена.")
                self.add_event("status", "Остановлено")
            except Exception as exc:
                self.add_event("error", f"{type(exc).__name__}: {exc}")
                self.add_event("status", "Ошибка")
            finally:
                with self.lock:
                    self.busy = False
                    self.cancel_event = None
                    if self.pending:
                        self.pending["result"]["ok"] = False
                        self.pending["event"].set()

        threading.Thread(target=run, name="JarvisAgent", daemon=True).start()

    def stop_task(self):
        with self.lock:
            if not self.busy or self.cancel_event is None:
                return False
            self.cancel_event.set()
            if self.pending:
                self.pending["result"]["ok"] = False
                self.pending["event"].set()
        self.add_event("status", "Останавливаю задачу…")
        return True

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


def _speech_request(config, endpoint, payload, content_type="application/json"):
    base = str(config.get("speech_base_url", "https://api.openai.com/v1")).rstrip("/")
    key = str(config.get("speech_api_key", "")).strip()
    if not key:
        raise ValueError("Добавь отдельный Speech API key в настройках голоса.")
    request = urllib.request.Request(
        base + endpoint, data=payload,
        headers={"Authorization": f"Bearer {key}", "Content-Type": content_type})
    try:
        with urllib.request.urlopen(request, timeout=min(int(config.get("request_timeout", 120)), 90)) as response:
            return response.read(), response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"Speech API HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Speech API недоступен: {exc}") from exc


def transcribe_audio(config, audio_b64, mime):
    raw = base64.b64decode(audio_b64, validate=True)
    if not raw or len(raw) > 20 * 1024 * 1024:
        raise ValueError("Аудиозапись пустая или превышает 20 МБ.")
    key = str(config.get("speech_api_key", "")).strip()
    if not key:
        if "wav" not in str(mime).lower():
            raise ValueError("Для локального распознавания нужен WAV. Включи cloud STT или используй актуальный интерфейс Jarvis.")
        model_path = Path(os.environ.get(
            "JARVIS_VOSK_MODEL",
            Path(__file__).resolve().parent.parent / "models" / "vosk-model-small-ru-0.22"))
        if not model_path.is_dir():
            raise RuntimeError(
                "Локальная модель Vosk не найдена. Установи Vosk и помести русскую модель "
                "в models/vosk-model-small-ru-0.22 либо задай JARVIS_VOSK_MODEL.")
        try:
            import speech_recognition as sr
            import vosk
            recognizer = sr.Recognizer()
            with sr.AudioFile(io.BytesIO(raw)) as source:
                audio_data = recognizer.record(source)
            model = vosk.Model(str(model_path))
            result = recognizer.recognize_vosk(audio_data, model=model)
            return str(json.loads(result).get("text", "")).strip()
        except Exception as exc:
            raise RuntimeError(f"Локальное распознавание Vosk не удалось: {exc}") from exc
    boundary = "----JarvisVoice" + uuid.uuid4().hex
    ext = "webm" if "webm" in mime else "ogg" if "ogg" in mime else "wav"
    fields = [
        (f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{config.get('speech_stt_model', 'gpt-transcribe')}\r\n").encode(),
        (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"voice.{ext}\"\r\nContent-Type: {mime}\r\n\r\n").encode()
        + raw + b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    data = b"".join(fields)
    response, _ = _speech_request(config, "/audio/transcriptions", data,
                                  f"multipart/form-data; boundary={boundary}")
    result = json.loads(response.decode("utf-8"))
    return str(result.get("text", "")).strip()


_LOCAL_TTS_LOCK = threading.RLock()


def _synthesize_local_speech(text):
    """Render speech with the vendored pyttsx3 package and Windows SAPI5."""
    import tempfile
    import pyttsx3

    with _LOCAL_TTS_LOCK:
        output_path = None
        try:
            with tempfile.NamedTemporaryFile(prefix="jarvis-voice-", suffix=".wav", delete=False) as tmp:
                output_path = tmp.name
            engine = pyttsx3.init()
            engine.save_to_file(text, output_path)
            engine.runAndWait()
            engine.stop()
            audio = Path(output_path).read_bytes()
            if not audio:
                raise RuntimeError("Windows SAPI5 не создал аудиофайл.")
            return base64.b64encode(audio).decode("ascii"), "audio/wav"
        finally:
            if output_path:
                try:
                    os.unlink(output_path)
                except OSError:
                    pass


def synthesize_speech(config, text):
    if not text or len(text) > 5000:
        raise ValueError("Текст для озвучки пустой или слишком длинный (лимит 5000 символов).")
    key = str(config.get("google_tts_api_key", "")).strip()
    if not key:
        return _synthesize_local_speech(text)
    voice = str(config.get("speech_voice", "ru-RU-Chirp3-HD-Charon"))
    parts = voice.split("-")
    language = "-".join(parts[:2]) if len(parts) >= 3 else "ru-RU"
    payload = json.dumps({
        "input": {"text": text},
        "voice": {"languageCode": language, "name": voice},
        "audioConfig": {"audioEncoding": "MP3", "speakingRate": 1.0},
    }, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        "https://texttospeech.googleapis.com/v1/text:synthesize?key=" + key,
        data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=min(int(config.get("request_timeout", 120)), 90)) as response:
            result = json.loads(response.read().decode("utf-8"))
        return str(result.get("audioContent", "")), "audio/mpeg"
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, ValueError) as exc:
        try:
            return _synthesize_local_speech(text)
        except Exception as local_exc:
            raise RuntimeError(f"Google TTS недоступен ({exc}); локальная озвучка тоже не сработала: {local_exc}") from exc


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
        size = min(int(self.headers.get("Content-Length", "0")), 25_000_000)
        value = json.loads((self.rfile.read(size) if size else b"{}").decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Ожидался JSON-объект.")
        return value

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/icons/"):
            icon_name = parsed.path[len("/icons/"):]
            if not icon_name.endswith(".svg") or Path(icon_name).name != icon_name:
                self.send_error(404)
                return
            icon_path = Path(__file__).resolve().parent.parent / "web" / "icons" / icon_name
            try:
                data = icon_path.read_bytes()
            except OSError:
                self.send_error(404, "Icon not found")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            self.wfile.write(data)
            return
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
            elif path == "/api/stop":
                self.send_json({"ok": self.state.stop_task()})
            elif path == "/api/answer":
                ok = self.state.answer_question(str(body.get("id", "")), str(body.get("answer", "")))
                self.send_json({"ok": ok}, 200 if ok else 404)
            elif path == "/api/approve":
                ok = self.state.answer_approval(str(body.get("id", "")), body.get("approved") is True)
                self.send_json({"ok": ok}, 200 if ok else 404)
            elif path == "/api/transcribe":
                transcript = transcribe_audio(self.state.config, str(body.get("audio", "")),
                                              str(body.get("mime", "audio/webm")))
                self.send_json({"text": transcript})
            elif path == "/api/speak":
                audio, mime = synthesize_speech(self.state.config, str(body.get("text", "")))
                self.send_json({"audio": audio, "mime": mime})
            elif path == "/api/settings":
                current = self.state.config.copy()
                for key in ("provider", "base_url", "api_key", "model", "workspace",
                            "max_steps", "request_timeout", "speech_api_key", "speech_base_url",
                            "speech_stt_model", "speech_voice", "speech_autoplay", "google_tts_api_key"):
                    if key in body and (key not in ("api_key", "speech_api_key", "google_tts_api_key") or str(body[key]).strip()):
                        current[key] = body[key]
                if current["provider"] not in ("ollama", "openai"):
                    raise ValueError("Неизвестный провайдер.")
                if not str(current["base_url"]).startswith(("http://", "https://")):
                    raise ValueError("URL должен начинаться с http:// или https://")
                if not str(current["speech_base_url"]).startswith(("http://", "https://")):
                    raise ValueError("Speech URL должен начинаться с http:// или https://")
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
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True).start()
    host, port = server.server_address
    url = f"http://{host}:{port}/"

    import webview
    import pystray
    from PIL import Image, ImageDraw

    class Bridge:
        _window = None

        def hide(self):
            if self._window:
                self._window.hide()

    bridge = Bridge()
    window = webview.create_window(
        "Malahitt Jarvis", url, width=1380, height=900, min_size=(980, 680),
        background_color="#090b12", text_select=True, confirm_close=False, js_api=bridge)
    bridge._window = window
    lifecycle = {"allow_close": False, "exiting": False}

    def on_closing():
        if lifecycle["allow_close"]:
            return True
        window.hide()
        return False

    window.events.closing += on_closing

    def tray_image():
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.ellipse((4, 4, 60, 60), fill=(24, 20, 43, 255), outline=(169, 143, 255, 255), width=3)
        draw.ellipse((17, 17, 47, 47), fill=(126, 91, 255, 255))
        draw.ellipse((25, 23, 35, 33), fill=(232, 224, 255, 255))
        return img

    def show_app(icon, item):
        window.show()
        window.restore()

    def hide_app(icon, item):
        window.hide()

    def exit_app(icon, item):
        if lifecycle["exiting"]:
            return
        lifecycle["exiting"] = True
        lifecycle["allow_close"] = True
        state.stop_task()
        try:
            window.destroy()
        finally:
            icon.stop()
            server.shutdown()
            server.server_close()

    icon = pystray.Icon(
        "MalahittJarvis", tray_image(), "Malahitt Jarvis",
        menu=pystray.Menu(
            pystray.MenuItem("Открыть Jarvis", show_app, default=True),
            pystray.MenuItem("Скрыть", hide_app),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Выход", exit_app),
        ))
    icon.run_detached()
    webview.start(debug=False)
    if not lifecycle["exiting"]:
        icon.stop()
        server.shutdown()
        server.server_close()
    return 0

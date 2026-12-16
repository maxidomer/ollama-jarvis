from __future__ import annotations

import json
import os
from pathlib import Path

APP_DIR = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "MalahittJarvis"
CONFIG_PATH = APP_DIR / "config.json"

DEFAULTS = {
    "provider": "ollama",
    "base_url": "http://localhost:11434",
    "api_key": "",
    "model": "qwen3:8b",
    "workspace": str(Path.home() / "Documents" / "JarvisWorkspace"),
    "max_steps": 8,
    "request_timeout": 120,
    "speech_api_key": "",
    "speech_base_url": "https://api.openai.com/v1",
    "speech_stt_model": "gpt-transcribe",
    "google_tts_api_key": "",
    "speech_voice": "ru-RU-Chirp3-HD-Charon",
    "speech_autoplay": True,
}


def load_config() -> dict:
    config = DEFAULTS.copy()
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        if CONFIG_PATH.exists():
            stored = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                config.update({k: v for k, v in stored.items() if k in DEFAULTS})
    except (OSError, json.JSONDecodeError):
        pass
    return config


def save_config(config: dict) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    clean = DEFAULTS.copy()
    clean.update({k: v for k, v in config.items() if k in DEFAULTS})
    temporary = CONFIG_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(CONFIG_PATH)


def ensure_workspace(config: dict) -> Path:
    path = Path(config["workspace"]).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path

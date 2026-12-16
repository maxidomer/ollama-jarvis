# Vendored voice libraries

Jarvis keeps selected third-party Python sources in this folder so the application can import them directly from the repository.

- `speech_recognition/` — speech-to-text adapters. Vosk can run offline when its runtime package and a compatible local model are installed.
- `pyttsx3/` — local text-to-speech. On Windows it uses SAPI5 and the installed Windows voices.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for attribution and full license locations.

## Runtime components

The source code alone is not a complete speech engine:
- `comtypes` is installed for the Windows SAPI5 driver.
- `vosk` installs the native Vosk runtime.
- A Vosk language model must be downloaded separately and placed in a local model directory.

No model weights or native binary wheels are stored in this repository.

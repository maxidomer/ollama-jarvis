# Third-party software notices

This directory contains vendored source code. The upstream files are kept under their original package names; each project retains its own license.

## SpeechRecognition

- Project: SpeechRecognition
- Copyright: Copyright (c) 2014-2025, Uberi and contributors
- Source: https://github.com/Uberi/speech_recognition
- License: BSD 3-Clause
- License text: [speech_recognition/LICENSE.txt](speech_recognition/LICENSE.txt)
- Included: core Python package and selected recognizer adapters (Vosk, Google, and Whisper).
- Notes: optional engines require their own runtime dependencies and/or model files. Vosk's native extension and acoustic models are not part of this source-only vendoring.

## pyttsx3

- Project: pyttsx3
- Copyright: Copyright (c) 2017-2025, Natesh M. Bhat and contributors
- Source: https://github.com/nateshmbhat/pyttsx3
- License: Mozilla Public License 2.0 (MPL-2.0)
- License text: [pyttsx3/LICENSE](pyttsx3/LICENSE)
- Included: Python package and platform drivers, including Windows SAPI5.
- Notes: Windows SAPI5 requires the separately installed `comtypes` dependency and the Windows speech voices installed on the system.

## Important

The vendored Python source does not include large speech-recognition models, operating-system speech engines, or native binary wheels. Those components are installed separately as declared in the project's requirements. Do not remove or alter the license files when redistributing this project.

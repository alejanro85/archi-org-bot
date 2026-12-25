# -*- coding: utf-8 -*-
"""Транскрибация короткого голосового сообщения (ogg -> wav) через faster-whisper.

Запуск:  "C:\\Program Files\\Python310\\python.exe" stt.py <wav> [model]
Печатает в stdout одну строку JSON: {"text": "..."}
"""
import json
import sys


def main():
    wav = sys.argv[1]
    model_name = sys.argv[2] if len(sys.argv) > 2 else "base"
    from faster_whisper import WhisperModel
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, info = model.transcribe(wav, language="ru", vad_filter=True, beam_size=3)
    text = " ".join(s.text.strip() for s in segments).strip()
    print(json.dumps({"text": text, "lang": getattr(info, "language", "ru")}, ensure_ascii=False))


if __name__ == "__main__":
    main()

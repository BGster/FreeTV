#!/usr/bin/env python3
"""Deterministic offline ASR stand-in for host tests and VM acceptance.

It validates that the given WAV path is a non-empty RIFF/WAVE file and prints a
fixed transcript (``FREETV_FAKE_ASR_TEXT`` overrides the default).  Replace it
with a real offline ASR command such as whisper.cpp or sherpa-onnx in production.
"""

from __future__ import annotations

import os
import sys
import wave
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: fake_asr.py <wav-path>", file=sys.stderr)
        return 2
    path = Path(argv[1])
    try:
        with wave.open(str(path), "rb") as handle:
            if handle.getnframes() <= 0:
                print("empty wav", file=sys.stderr)
                return 1
    except (OSError, wave.Error) as error:
        print(f"cannot read wav: {error}", file=sys.stderr)
        return 1
    print(os.environ.get("FREETV_FAKE_ASR_TEXT", "小飞，打开 Kodi"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

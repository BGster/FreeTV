from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

control = json.loads(Path(os.environ["FAKE_ORCA_CONTROL"]).read_text(encoding="utf-8"))
config_path = os.environ.get("OPENCODE_CONFIG")
if not config_path:
    raise SystemExit(90)
config = json.loads(Path(config_path).read_text(encoding="utf-8"))
if "freetv" not in config.get("mcp", {}):
    raise SystemExit(91)
prompt = sys.stdin.read()
required_pending = control.get("require_pending")
if required_pending:
    if '"pending_media": null' in prompt:
        raise SystemExit(92)
    if isinstance(required_pending, str) and required_pending not in prompt:
        raise SystemExit(92)
if control.get("sleep"):
    time.sleep(control["sleep"])
if control.get("marker"):
    Path(control["marker"]).write_text("finished", encoding="utf-8")
if control.get("stderr"):
    sys.stderr.write(control["stderr"])
if control.get("exit"):
    raise SystemExit(control["exit"])
text = control.get("text")
if text is None:
    text = json.dumps(control["plan"], ensure_ascii=False)
print(json.dumps({"type": "text", "part": {"text": text}}, ensure_ascii=False), flush=True)

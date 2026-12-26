"""Small CLI helper used by scripts/install-agent-runtimes.sh to print probe results."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from freetv.agent_runtime import (
    ARCHITECTURE,
    probe_agent_stack,
    probe_backend,
    probe_mcp_server,
)


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key.strip()] = value
    return values


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="freetv-agent-probe")
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--env-file")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    env = dict(os.environ)
    if args.env_file:
        env.update(load_env_file(Path(args.env_file)))
    state_dir = Path(args.state_dir)
    stack = probe_agent_stack(env)
    report = {
        "state_dir": str(state_dir),
        "architecture": ARCHITECTURE,
        "backends": {name: probe_backend(name, env) for name in ("rules", "orca", "pi", "magpie")},
        "agent_stack": stack,
        "layers": stack["layers"],
        "effective_chain": stack["effective_chain"],
        "degrade_reason": stack["degrade_reason"],
        "mcp_server": probe_mcp_server(),
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    for name, info in report["backends"].items():
        state = "available" if info.get("available") else "unavailable"
        installed = "installed" if info.get("installed") else "not-installed"
        version = info.get("version") or "-"
        detail = info.get("detail") or ""
        print(f"[agent-runtimes] {name}: {state} ({installed}, version={version}) {detail}".rstrip())
    for name in ("magpie", "pi", "orca"):
        layer = report["layers"][name]
        status = "ready" if layer.get("ready") else "not-ready"
        detail = layer.get("detail") or ""
        print(f"[agent-runtimes] layer:{name}: {status} {detail}".rstrip())
    chain = " -> ".join(report["effective_chain"])
    print(f"[agent-runtimes] agent_stack: {'ready' if stack.get('available') else 'unavailable'} chain={chain}")
    if report["degrade_reason"]:
        print(f"[agent-runtimes] degrade: {report['degrade_reason']}")
    mcp = report["mcp_server"]
    print(f"[agent-runtimes] mcp_server: {'ok' if mcp.get('available') else 'unavailable'} tools={mcp.get('tool_count', 0)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

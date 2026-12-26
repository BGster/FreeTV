"""Linux physical gamepad detection, RetroArch autoconfig and hardware preflight."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

FAMILY_XBOX = "xbox"
FAMILY_SWITCH = "switch"
FAMILY_PLAYSTATION = "playstation"
FAMILY_GENERIC = "generic"

# vendor:product (lower-case 4-digit hex) -> controller family
KNOWN_DEVICES: dict[tuple[str, str], str] = {
    # Microsoft Xbox 360 / One / Series controllers
    ("045e", "028e"): FAMILY_XBOX,
    ("045e", "028f"): FAMILY_XBOX,
    ("045e", "02d1"): FAMILY_XBOX,
    ("045e", "02e3"): FAMILY_XBOX,
    ("045e", "02fd"): FAMILY_XBOX,
    ("045e", "0b12"): FAMILY_XBOX,
    ("045e", "0b13"): FAMILY_XBOX,
    ("045e", "0b20"): FAMILY_XBOX,
    ("045e", "0b21"): FAMILY_XBOX,
    ("045e", "0b22"): FAMILY_XBOX,
    # Nintendo Switch Pro Controller / Joy-Con
    ("057e", "2006"): FAMILY_SWITCH,
    ("057e", "2007"): FAMILY_SWITCH,
    ("057e", "2009"): FAMILY_SWITCH,
    ("057e", "200e"): FAMILY_SWITCH,
    ("057e", "200f"): FAMILY_SWITCH,
    # Sony DualShock / DualSense
    ("054c", "0268"): FAMILY_PLAYSTATION,
    ("054c", "05c4"): FAMILY_PLAYSTATION,
    ("054c", "09cc"): FAMILY_PLAYSTATION,
    ("054c", "0ba0"): FAMILY_PLAYSTATION,
    ("054c", "0ce6"): FAMILY_PLAYSTATION,
}
XBOX_VENDOR = "045e"
NINTENDO_VENDOR = "057e"
SONY_VENDOR = "054c"

_NAME_FAMILY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (FAMILY_XBOX, ("xbox", "x-box", "xinput", "x-input", "microsoft controller")),
    (FAMILY_SWITCH, ("nintendo", "switch", "joy-con", "joycon", "pro controller")),
    (
        FAMILY_PLAYSTATION,
        ("playstation", "dualshock", "dualsense", "sony", "ps3", "ps4", "ps5"),
    ),
)
_GAMEPAD_KEYWORDS = (
    "gamepad",
    "game pad",
    "joystick",
    "controller",
    "xbox",
    "x-box",
    "xinput",
    "nintendo",
    "switch",
    "joy-con",
    "joycon",
    "playstation",
    "dualshock",
    "dualsense",
)
_NON_GAMEPAD_KEYWORDS = (
    "keyboard",
    "mouse",
    "touchpad",
    "touchscreen",
    "trackpad",
    "tablet",
    "lid switch",
    "power button",
    "sleep button",
)

# RetroArch udev autoconfig mapping templates per controller model.
_AUTOCONFIG_TEMPLATES: dict[str, dict[str, Any]] = {
    "xbox": {
        "display_name": "Xbox Series Controller",
        "buttons": {
            "a": "0",
            "b": "1",
            "x": "2",
            "y": "3",
            "l": "4",
            "r": "5",
            "select": "6",
            "start": "7",
            "l3": "9",
            "r3": "10",
            "home": "11",
        },
        "labels": {
            "a": "A",
            "b": "B",
            "x": "X",
            "y": "Y",
            "l": "LB",
            "r": "RB",
            "select": "View",
            "start": "Menu",
            "l3": "L3",
            "r3": "R3",
            "home": "Xbox",
        },
        "axes": {
            "l2_axis": "+2",
            "r2_axis": "+5",
            "l_x_plus_axis": "+0",
            "l_x_minus_axis": "-0",
            "l_y_plus_axis": "+1",
            "l_y_minus_axis": "-1",
            "r_x_plus_axis": "+3",
            "r_x_minus_axis": "-3",
            "r_y_plus_axis": "+4",
            "r_y_minus_axis": "-4",
        },
        "hat": "h0",
    },
    "switch-pro": {
        "display_name": "Nintendo Switch Pro Controller",
        # Standard physical positions: 0=south(B), 1=east(A), 2=west(Y), 3=north(X)
        "buttons": {
            "a": "1",
            "b": "0",
            "x": "3",
            "y": "2",
            "l": "4",
            "r": "5",
            "l2": "6",
            "r2": "7",
            "select": "8",
            "start": "9",
            "l3": "10",
            "r3": "11",
            "home": "12",
        },
        "labels": {
            "a": "A",
            "b": "B",
            "x": "X",
            "y": "Y",
            "l": "L",
            "r": "R",
            "l2": "ZL",
            "r2": "ZR",
            "select": "Minus",
            "start": "Plus",
            "l3": "L3",
            "r3": "R3",
            "home": "HOME",
        },
        "axes": {
            "l_x_plus_axis": "+0",
            "l_x_minus_axis": "-0",
            "l_y_plus_axis": "+1",
            "l_y_minus_axis": "-1",
            "r_x_plus_axis": "+2",
            "r_x_minus_axis": "-2",
            "r_y_plus_axis": "+3",
            "r_y_minus_axis": "-3",
        },
        "hat": "h0",
    },
    "switch-joycon": {
        "display_name": "Nintendo Switch Joy-Con",
        # Joy-Con share the Switch face layout (A/B and X/Y physically swapped)
        "buttons": {
            "a": "1",
            "b": "0",
            "x": "3",
            "y": "2",
            "l": "4",
            "r": "5",
            "l2": "6",
            "r2": "7",
            "select": "8",
            "start": "9",
            "l3": "10",
            "r3": "11",
            "home": "12",
        },
        "labels": {
            "a": "A",
            "b": "B",
            "x": "X",
            "y": "Y",
            "l": "L",
            "r": "R",
            "l2": "ZL",
            "r2": "ZR",
            "select": "Minus",
            "start": "Plus",
            "l3": "L3",
            "r3": "R3",
            "home": "HOME",
        },
        "axes": {
            "l_x_plus_axis": "+0",
            "l_x_minus_axis": "-0",
            "l_y_plus_axis": "+1",
            "l_y_minus_axis": "-1",
            "r_x_plus_axis": "+2",
            "r_x_minus_axis": "-2",
            "r_y_plus_axis": "+3",
            "r_y_minus_axis": "-3",
        },
        "hat": "h0",
    },
    "dualshock4": {
        "display_name": "Sony DualShock 4",
        "buttons": {
            "a": "0",
            "b": "1",
            "x": "2",
            "y": "3",
            "l": "4",
            "r": "5",
            "l2": "6",
            "r2": "7",
            "select": "8",
            "start": "9",
            "l3": "10",
            "r3": "11",
            "home": "12",
        },
        "labels": {
            "a": "Cross",
            "b": "Circle",
            "x": "Square",
            "y": "Triangle",
            "l": "L1",
            "r": "R1",
            "l2": "L2",
            "r2": "R2",
            "select": "Share",
            "start": "Options",
            "l3": "L3",
            "r3": "R3",
            "home": "PS",
        },
        "axes": {
            "l_x_plus_axis": "+0",
            "l_x_minus_axis": "-0",
            "l_y_plus_axis": "+1",
            "l_y_minus_axis": "-1",
            "r_x_plus_axis": "+2",
            "r_x_minus_axis": "-2",
            "r_y_plus_axis": "+3",
            "r_y_minus_axis": "-3",
        },
        "hat": "h0",
    },
    "dualsense": {
        "display_name": "Sony DualSense",
        "buttons": {
            "a": "0",
            "b": "1",
            "x": "2",
            "y": "3",
            "l": "4",
            "r": "5",
            "l2": "6",
            "r2": "7",
            "select": "8",
            "start": "9",
            "l3": "10",
            "r3": "11",
            "home": "12",
        },
        "labels": {
            "a": "Cross",
            "b": "Circle",
            "x": "Square",
            "y": "Triangle",
            "l": "L1",
            "r": "R1",
            "l2": "L2",
            "r2": "R2",
            "select": "Create",
            "start": "Options",
            "l3": "L3",
            "r3": "R3",
            "home": "PS",
        },
        "axes": {
            "l_x_plus_axis": "+0",
            "l_x_minus_axis": "-0",
            "l_y_plus_axis": "+1",
            "l_y_minus_axis": "-1",
            "r_x_plus_axis": "+2",
            "r_x_minus_axis": "-2",
            "r_y_plus_axis": "+3",
            "r_y_minus_axis": "-3",
        },
        "hat": "h0",
    },
    "generic": {
        "display_name": "Generic Gamepad",
        "buttons": {
            "a": "0",
            "b": "1",
            "x": "2",
            "y": "3",
            "l": "4",
            "r": "5",
            "l2": "6",
            "r2": "7",
            "select": "8",
            "start": "9",
            "l3": "10",
            "r3": "11",
            "home": "12",
        },
        "labels": {
            "a": "A",
            "b": "B",
            "x": "X",
            "y": "Y",
            "l": "L1",
            "r": "R1",
            "l2": "L2",
            "r2": "R2",
            "select": "Select",
            "start": "Start",
            "l3": "L3",
            "r3": "R3",
            "home": "Home",
        },
        "axes": {
            "l_x_plus_axis": "+0",
            "l_x_minus_axis": "-0",
            "l_y_plus_axis": "+1",
            "l_y_minus_axis": "-1",
            "r_x_plus_axis": "+2",
            "r_x_minus_axis": "-2",
            "r_y_plus_axis": "+3",
            "r_y_minus_axis": "-3",
        },
        "hat": "h0",
    },
}

# Standard catalogue written by --generate-autoconfig so all three families are
# covered even when no physical pad is attached.
STANDARD_AUTOCONFIGS: tuple[tuple[str, str, str, str], ...] = (
    ("xbox", "Xbox Series Controller", "045e", "0b13"),
    ("switch-pro", "Nintendo Switch Pro Controller", "057e", "2009"),
    ("switch-joycon", "Nintendo Switch Joy-Con", "057e", "2006"),
    ("dualshock4", "Sony DualShock 4", "054c", "09cc"),
    ("dualsense", "Sony DualSense", "054c", "0ce6"),
)


@dataclass(frozen=True)
class Gamepad:
    name: str
    family: str
    model: str
    vendor: str
    product: str
    device: str
    sysfs_path: str
    bus: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _normalize_hex(value: str) -> str:
    raw = str(value or "").strip().lower()
    if raw.startswith("0x"):
        raw = raw[2:]
    raw = raw.lstrip("0") or raw
    if not raw:
        return ""
    if not re.fullmatch(r"[0-9a-f]+", raw):
        return ""
    return raw.zfill(4)


def _hex_to_decimal(value: str, fallback: str = "0") -> str:
    normalized = _normalize_hex(value)
    if not normalized:
        return fallback
    try:
        return str(int(normalized, 16))
    except ValueError:
        return fallback


def identify_family(vendor: str = "", product: str = "", name: str = "") -> str:
    """Classify a controller as xbox / switch / playstation / generic."""
    vid = _normalize_hex(vendor)
    pid = _normalize_hex(product)
    if (vid, pid) in KNOWN_DEVICES:
        return KNOWN_DEVICES[(vid, pid)]
    lowered = str(name or "").casefold()
    for family, keywords in _NAME_FAMILY_KEYWORDS:
        if any(keyword in lowered for keyword in keywords):
            return family
    if vid == XBOX_VENDOR:
        return FAMILY_XBOX
    if vid == NINTENDO_VENDOR:
        return FAMILY_SWITCH
    if vid == SONY_VENDOR:
        return FAMILY_PLAYSTATION
    return FAMILY_GENERIC


def _model_for(family: str, name: str, vendor: str, product: str) -> str:
    vid = _normalize_hex(vendor)
    pid = _normalize_hex(product)
    lowered = str(name or "").casefold()
    if family == FAMILY_XBOX:
        return "xbox"
    if family == FAMILY_SWITCH:
        if "joy-con" in lowered or "joycon" in lowered or pid in {"2006", "2007"}:
            return "switch-joycon"
        return "switch-pro"
    if family == FAMILY_PLAYSTATION:
        if "dualsense" in lowered or pid in {"0ba0", "0ce6"} or vid == SONY_VENDOR and pid and pid >= "0ba0":
            return "dualsense"
        return "dualshock4"
    return "generic"


def _looks_like_gamepad(name: str) -> bool:
    lowered = str(name or "").casefold()
    if not lowered:
        return False
    return any(keyword in lowered for keyword in _GAMEPAD_KEYWORDS)


def _looks_like_non_gamepad(name: str) -> bool:
    lowered = str(name or "").casefold()
    return any(keyword in lowered for keyword in _NON_GAMEPAD_KEYWORDS)


def _attr_candidates(entry: Path, attr: str) -> list[Path]:
    candidates: list[Path] = [entry / "device" / attr]
    try:
        resolved = entry.resolve()
    except OSError:
        resolved = entry
    candidates.extend([
        resolved / "device" / attr,
        resolved.parent / attr,
        entry / attr,
    ])
    if not entry.is_symlink():
        candidates.append(entry.parent / attr)
    seen: set[str] = set()
    unique: list[Path] = []
    for candidate in candidates:
        key = str(candidate)
        if key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique


def _read_attr(entry: Path, attr: str) -> str:
    for candidate in _attr_candidates(entry, attr):
        if candidate.is_file():
            value = _read_text(candidate)
            if value:
                return value
    return ""


def _device_node(dev_root: Path, entry_name: str) -> str:
    candidate = dev_root / "input" / entry_name
    if candidate.exists():
        return str(candidate)
    return ""


def detect_gamepads(
    sysfs_root: str | Path = "/sys",
    dev_root: str | Path = "/dev",
) -> list[dict[str, Any]]:
    """Detect physical gamepads from sysfs/dev without requiring real hardware."""
    sysfs = Path(sysfs_root)
    dev = Path(dev_root)
    input_class = sysfs / "class" / "input"
    if not input_class.is_dir():
        return []
    entries = [
        entry for entry in input_class.iterdir()
        if entry.name.startswith(("js", "event"))
    ]
    entries.sort(key=lambda item: (0 if item.name.startswith("js") else 1, item.name))
    gamepads: list[Gamepad] = []
    seen: set[tuple[str, str, str]] = set()
    for entry in entries:
        is_js = entry.name.startswith("js")
        name = _read_attr(entry, "name")
        vendor = _normalize_hex(_read_attr(entry, "id/vendor"))
        product = _normalize_hex(_read_attr(entry, "id/product"))
        bus = _read_attr(entry, "id/bustype")
        if not name and not is_js:
            continue
        if not is_js:
            if _looks_like_non_gamepad(name):
                continue
            family = identify_family(vendor, product, name)
            if family == FAMILY_GENERIC and not _looks_like_gamepad(name):
                continue
        else:
            family = identify_family(vendor, product, name)
        key = (name, vendor, product)
        if key in seen:
            continue
        seen.add(key)
        model = _model_for(family, name, vendor, product)
        gamepads.append(Gamepad(
            name=name or entry.name,
            family=family,
            model=model,
            vendor=vendor,
            product=product,
            device=_device_node(dev, entry.name),
            sysfs_path=str(entry),
            bus=bus,
        ))
    gamepads.sort(key=lambda pad: (pad.name.casefold(), pad.vendor, pad.product))
    return [pad.to_dict() for pad in gamepads]


def _safe_filename(display_name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", display_name).strip("_.")
    return (cleaned or "gamepad") + ".cfg"


def render_autoconfig(
    display_name: str,
    model: str,
    vendor: str = "",
    product: str = "",
) -> str:
    """Render a RetroArch udev autoconfig .cfg body."""
    template = _AUTOCONFIG_TEMPLATES.get(model) or _AUTOCONFIG_TEMPLATES["generic"]
    lines = [
        'input_driver = "udev"',
        f'input_device = "{display_name}"',
        f'input_vendor_id = "{_hex_to_decimal(vendor)}"',
        f'input_product_id = "{_hex_to_decimal(product)}"',
    ]
    buttons: dict[str, str] = template["buttons"]
    labels: dict[str, str] = template["labels"]
    for action in (
        "a", "b", "x", "y", "l", "r", "l2", "r2",
        "select", "start", "l3", "r3", "home",
    ):
        if action not in buttons:
            continue
        lines.append(f'input_{action}_btn = "{buttons[action]}"')
        lines.append(f'input_{action}_btn_label = "{labels.get(action, action)}"')
    axes: dict[str, str] = template["axes"]
    for key in (
        "l_x_plus_axis", "l_x_minus_axis", "l_y_plus_axis", "l_y_minus_axis",
        "r_x_plus_axis", "r_x_minus_axis", "r_y_plus_axis", "r_y_minus_axis",
        "l2_axis", "r2_axis",
    ):
        if key in axes:
            lines.append(f"input_{key} = \"{axes[key]}\"")
    hat = template.get("hat", "h0")
    for direction in ("up", "down", "left", "right"):
        lines.append(f'input_{direction}_btn = "{hat}{direction}"')
    return "\n".join(lines) + "\n"


def generate_autoconfig(gamepad: dict[str, Any]) -> str:
    """Render a RetroArch autoconfig for a detected gamepad dict."""
    model = str(gamepad.get("model") or "generic")
    name = str(gamepad.get("name") or "Gamepad")
    vendor = str(gamepad.get("vendor") or "")
    product = str(gamepad.get("product") or "")
    return render_autoconfig(name, model, vendor, product)


def standard_autoconfigs() -> dict[str, str]:
    """Return filename -> cfg content for all standard controller layouts."""
    output: dict[str, str] = {}
    for model, display_name, vendor, product in STANDARD_AUTOCONFIGS:
        filename = _safe_filename(display_name)
        output[filename] = render_autoconfig(display_name, model, vendor, product)
    return output


def generate_udev_rules() -> str:
    """Render a udev rules template granting non-root access to gamepads."""
    lines = [
        "# FreeTV gamepad access rules",
        "# Install: sudo cp 99-freetv-gamepads.rules /etc/udev/rules.d/",
        "#          sudo udevadm control --reload-rules && sudo udevadm trigger",
        'KERNEL=="js*", SUBSYSTEM=="input", MODE="0660", GROUP="input", TAG+="uaccess"',
        'SUBSYSTEM=="input", KERNEL=="event*", MODE="0660", GROUP="input", TAG+="uaccess"',
    ]
    name_patterns = (
        "*Xbox*", "*Microsoft*", "*X-Box*",
        "*Nintendo*", "*Switch*", "*Joy-Con*",
        "*PlayStation*", "*DualShock*", "*DualSense*", "*Sony*",
    )
    for pattern in name_patterns:
        lines.append(
            f'SUBSYSTEM=="input", ATTRS{{name}}=="{pattern}", '
            'MODE="0660", GROUP="input", TAG+="uaccess"'
        )
        lines.append(
            f'SUBSYSTEM=="hidraw", ATTRS{{name}}=="{pattern}", '
            'MODE="0660", GROUP="input", TAG+="uaccess"'
        )
    return "\n".join(lines) + "\n"


def generate_autoconfig_files(
    directory: str | Path,
    gamepads: Iterable[dict[str, Any]] | None = None,
    *,
    dry_run: bool = False,
) -> dict[str, str]:
    """Write standard autoconfigs plus one per detected pad; returns path -> content."""
    target_dir = Path(directory)
    contents = standard_autoconfigs()
    for gamepad in gamepads or []:
        display_name = str(gamepad.get("name") or "Gamepad")
        filename = _safe_filename(display_name)
        model = str(gamepad.get("model") or "generic")
        contents[filename] = render_autoconfig(
            display_name,
            model,
            str(gamepad.get("vendor") or ""),
            str(gamepad.get("product") or ""),
        )
    written: dict[str, str] = {}
    if not dry_run:
        target_dir.mkdir(parents=True, exist_ok=True)
        for filename, content in contents.items():
            path = target_dir / filename
            path.write_text(content, encoding="utf-8")
            written[str(path)] = content
        return written
    for filename, content in contents.items():
        written[str(target_dir / filename)] = content
    return written


def _check(status: str, detail: str, path: str, evidence: list[str] | None = None) -> dict[str, Any]:
    return {
        "status": status,
        "detail": detail,
        "path": path,
        "evidence": list(evidence or []),
    }


def _probe_display(sysfs: Path) -> dict[str, Any]:
    drm = sysfs / "class" / "drm"
    if not drm.is_dir():
        return _check("missing", "未找到 DRM/KMS 显示子系统 (/sys/class/drm)", str(drm))
    connectors: list[dict[str, str]] = []
    for entry in sorted(drm.iterdir()):
        if not re.match(r"card\d+-", entry.name):
            continue
        state = _read_text(entry / "status") or "unknown"
        connectors.append({"name": entry.name, "status": state})
    connected = [item["name"] for item in connectors if item["status"] == "connected"]
    if connected:
        return _check(
            "ready",
            f"检测到 {len(connected)} 个已连接显示输出",
            str(drm),
            connected,
        )
    if connectors:
        return _check(
            "warn",
            "检测到 DRM 连接器但没有已连接显示输出",
            str(drm),
            [item["name"] for item in connectors],
        )
    return _check("warn", "DRM 目录存在但未发现 card 连接器", str(drm))


def _probe_gpu(dev: Path) -> dict[str, Any]:
    dri = dev / "dri"
    if not dri.is_dir():
        return _check("missing", "未找到 GPU 设备目录 (/dev/dri)", str(dri))
    render_nodes = sorted(path.name for path in dri.glob("renderD*"))
    card_nodes = sorted(path.name for path in dri.glob("card*"))
    if render_nodes:
        return _check(
            "ready",
            "GPU 渲染节点可用",
            str(dri),
            render_nodes + card_nodes,
        )
    if card_nodes:
        return _check(
            "warn",
            "仅发现 GPU card 节点，缺少 /dev/dri/renderD* 渲染节点",
            str(dri),
            card_nodes,
        )
    return _check("warn", "/dev/dri 存在但没有 GPU 设备节点", str(dri))


def _probe_audio(proc: Path) -> dict[str, Any]:
    asound = proc / "asound"
    if not asound.is_dir():
        return _check("missing", "未找到 ALSA 音频子系统 (/proc/asound)", str(asound))
    cards_text = _read_text(asound / "cards")
    card_dirs = sorted(
        path.name for path in asound.iterdir() if path.name.startswith("card")
    )
    if cards_text or card_dirs:
        evidence = []
        if cards_text:
            evidence.extend(
                line.split(":", 1)[0].strip()
                for line in cards_text.splitlines()
                if line.strip()
            )
        evidence.extend(card_dirs)
        if evidence:
            unique = list(dict.fromkeys(item for item in evidence if item))
            return _check("ready", "检测到 ALSA 声卡", str(asound), unique)
    return _check("warn", "ALSA 目录为空，未发现声卡", str(asound))


def _probe_input(dev: Path) -> dict[str, Any]:
    input_dir = dev / "input"
    if not input_dir.is_dir():
        return _check("missing", "未找到输入设备目录 (/dev/input)", str(input_dir))
    nodes = sorted(
        path.name
        for path in input_dir.iterdir()
        if path.name.startswith(("js", "event"))
    )
    if nodes:
        return _check("ready", "检测到输入设备节点", str(input_dir), nodes)
    return _check("warn", "/dev/input 存在但没有 js*/event* 设备", str(input_dir))


def _probe_power(sysfs: Path) -> dict[str, Any]:
    supplies_dir = sysfs / "class" / "power_supply"
    if not supplies_dir.is_dir():
        return _check("missing", "未找到电源/ACPI 目录 (/sys/class/power_supply)", str(supplies_dir))
    supplies = sorted(path.name for path in supplies_dir.iterdir())
    if supplies:
        return _check("ready", "检测到电源设备", str(supplies_dir), supplies)
    return _check(
        "warn",
        "未暴露电源设备（常见于虚拟机或纯台式机）",
        str(supplies_dir),
    )


def hardware_readiness_probe(
    *,
    sysfs_root: str | Path = "/sys",
    dev_root: str | Path = "/dev",
    proc_root: str | Path = "/proc",
) -> dict[str, Any]:
    """Preflight probe for physical hardware porting readiness."""
    sysfs = Path(sysfs_root)
    dev = Path(dev_root)
    proc = Path(proc_root)
    checks = {
        "display": _probe_display(sysfs),
        "gpu": _probe_gpu(dev),
        "audio": _probe_audio(proc),
        "input": _probe_input(dev),
        "power": _probe_power(sysfs),
    }
    statuses = [item["status"] for item in checks.values()]
    counts = {
        "ready": statuses.count("ready"),
        "warn": statuses.count("warn"),
        "missing": statuses.count("missing"),
    }
    if counts["missing"]:
        overall = "missing"
    elif counts["warn"]:
        overall = "warn"
    else:
        overall = "ready"
    gamepads = detect_gamepads(sysfs, dev)
    return {
        "ok": True,
        "status": overall,
        "ready": overall == "ready",
        "counts": counts,
        "checks": checks,
        "gamepads": gamepads,
    }


def _format_report(report: dict[str, Any]) -> str:
    lines = [f"FreeTV hardware preflight · status={report['status']} ready={report['ready']}"]
    for name, check in report["checks"].items():
        lines.append(f"  [{check['status']}] {name}: {check['detail']} ({check['path']})")
    gamepads = report.get("gamepads") or []
    if gamepads:
        lines.append(f"Gamepads ({len(gamepads)}):")
        for pad in gamepads:
            lines.append(
                f"  - {pad['name']} [{pad['family']}/{pad['model']}] "
                f"{pad['vendor']}:{pad['product']} {pad['device'] or pad['sysfs_path']}"
            )
    else:
        lines.append("Gamepads: 未检测到实体手柄")
    files = report.get("files")
    if files:
        lines.append("Files:")
        for path in sorted(files):
            lines.append(f"  - {path}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="freetv-peripherals",
        description="Detect Linux gamepads, generate RetroArch autoconfig/udev rules and probe hardware readiness.",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON output")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="do not write files; report what would be generated",
    )
    parser.add_argument(
        "--generate-autoconfig",
        metavar="DIR",
        help="write RetroArch autoconfig .cfg files into DIR",
    )
    parser.add_argument(
        "--generate-udev",
        metavar="PATH",
        help="write udev rules template to PATH",
    )
    parser.add_argument("--sysfs-root", default="/sys", help="sysfs root (default: /sys)")
    parser.add_argument("--dev-root", default="/dev", help="dev root (default: /dev)")
    parser.add_argument("--proc-root", default="/proc", help="proc root (default: /proc)")
    args = parser.parse_args(argv)

    report = hardware_readiness_probe(
        sysfs_root=args.sysfs_root,
        dev_root=args.dev_root,
        proc_root=args.proc_root,
    )
    generated_paths: dict[str, str] = {}
    if args.generate_autoconfig:
        generated_paths.update(generate_autoconfig_files(
            args.generate_autoconfig,
            report["gamepads"],
            dry_run=args.dry_run,
        ))
    if args.generate_udev:
        rules = generate_udev_rules()
        target = Path(args.generate_udev)
        if not args.dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(rules, encoding="utf-8")
        generated_paths[str(target)] = rules
    if generated_paths:
        report["files"] = generated_paths
        report["dry_run"] = bool(args.dry_run)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())

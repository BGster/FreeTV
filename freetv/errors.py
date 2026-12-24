"""Stable, speakable messages for structured runtime errors."""

from __future__ import annotations

_MESSAGES = {
    "CANCELLED": "操作已取消。",
    "CONFIRM_REQUIRED": "这个操作需要人工确认，请在 30 秒内确认后重试。",
    "CONFIRM_DENIED": "操作未获确认，设备状态未改变。",
    "CONFIRM_EXPIRED": "确认已超过 30 秒，操作未执行。",
    "INVALID_ARGUMENT": "请求参数不符合工具要求，请换一种说法。",
    "NOT_FOUND": "没有找到匹配的内容。",
    "ORCA_UNAVAILABLE": "Orca 规划器当前不可用，请检查配置或改用 scripted。",
    "PLANNER_INVALID_RESPONSE": "Orca 返回了无法理解的计划，请重试或改用 scripted。",
    "POLICY_BLOCKED": "这个操作已被安全策略禁止。",
    "TIMEOUT": "操作超时，请稍后重试。",
    "INTERNAL": "内部错误，请稍后重试。",
    "UNSUPPORTED_BACKEND": "当前设备后端不支持这个操作。",
    "UNAVAILABLE": "当前服务不可用，请稍后重试。",
}


def user_message_for_error(code: str | None) -> str:
    return _MESSAGES.get(code or "", "操作失败，请稍后重试。")

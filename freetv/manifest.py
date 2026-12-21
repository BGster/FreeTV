"""Static five-tool manifest and the JSON Schema subset it uses."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any


class SchemaError(ValueError):
    """An argument or result does not match the static manifest."""


def _type_matches(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return False


def validate(value: Any, schema: dict[str, Any], path: str = "$") -> Any:
    """Validate and copy a value, applying property defaults recursively."""
    if "const" in schema and value != schema["const"]:
        raise SchemaError(f"{path}: expected constant {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError(f"{path}: expected one of {schema['enum']!r}")
    expected_type = schema.get("type")
    if expected_type and not _type_matches(value, expected_type):
        raise SchemaError(f"{path}: expected {expected_type}")

    if expected_type == "object":
        result = copy.deepcopy(value)
        properties = schema.get("properties", {})
        for key, definition in properties.items():
            if key not in result and "default" in definition:
                result[key] = copy.deepcopy(definition["default"])
        missing = [key for key in schema.get("required", []) if key not in result]
        if missing:
            raise SchemaError(f"{path}: missing required properties {missing}")
        if schema.get("additionalProperties") is False:
            unknown = sorted(set(result) - set(properties))
            if unknown:
                raise SchemaError(f"{path}: unsupported properties {unknown}")
        for key, item in list(result.items()):
            if key in properties:
                result[key] = validate(item, properties[key], f"{path}.{key}")
        return result

    if expected_type == "array":
        if len(value) > schema.get("maxItems", len(value)):
            raise SchemaError(f"{path}: too many items")
        if "items" in schema:
            return [validate(item, schema["items"], f"{path}[{index}]") for index, item in enumerate(value)]
        return copy.deepcopy(value)

    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            raise SchemaError(f"{path}: string is too short")
        if len(value) > schema.get("maxLength", len(value)):
            raise SchemaError(f"{path}: string is too long")
    if _type_matches(value, "integer") or _type_matches(value, "number"):
        if value < schema.get("minimum", value):
            raise SchemaError(f"{path}: below minimum")
        if value > schema.get("maximum", value):
            raise SchemaError(f"{path}: above maximum")
    return copy.deepcopy(value)


class ToolManifest:
    """Validated, immutable-by-convention registry; there are no plugins."""

    def __init__(self, path: Path | None = None) -> None:
        manifest_path = path or Path(__file__).with_name("manifest.json")
        with manifest_path.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)
        tools = raw.get("tools")
        if raw.get("schema_version") != "1.0.0" or not isinstance(tools, list):
            raise ValueError("invalid Stage 0 manifest header")
        names = [tool.get("id") for tool in tools]
        expected = ["app.launch", "media.search_play", "device.set_volume", "ui.notify", "screen.observe"]
        if names != expected or len(set(names)) != 5:
            raise ValueError("Stage 0 manifest must contain the five canonical tools in order")
        for tool in tools:
            for field in ("version", "risk", "timeout_ms", "cost", "input_schema", "output_schema"):
                if field not in tool:
                    raise ValueError(f"{tool['id']}: missing manifest field {field}")
        self.backend = raw["backend"]
        self._tools = {tool["id"]: tool for tool in tools}

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._tools)

    def get(self, name: str) -> dict[str, Any]:
        return self._tools[name]

    def arguments(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(arguments, dict):
            raise SchemaError("$: expected object")
        return validate(arguments, self.get(name)["input_schema"])

    def output(self, name: str, output: dict[str, Any]) -> dict[str, Any]:
        return validate(output, self.get(name)["output_schema"])

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0.0",
            "backend": self.backend,
            "tools": [copy.deepcopy(self.get(name)) for name in self.names],
        }

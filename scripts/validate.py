#!/usr/bin/env python3
# scripts/validate.py
"""
Local validation for catalog.json (PELDRUN Extension Catalog).

Mirrors the checks performed by the CI workflow
(.github/workflows/validate-catalog.yml) and the JSON Schema at
schema/catalog.schema.json, so contributors can catch problems BEFORE
pushing. Standard library only -- runs on any machine with Python 3.10+.

Exit code: 0 on success, 1 on any failure (all failures printed at once).
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
CATALOG_PATH = REPO_ROOT / "catalog.json"

SUPPORTED_SCHEMA_VERSIONS = {1}

EXTENSION_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
VERSION_PATTERN = re.compile(
    r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
SHA256_HEX_PATTERN = re.compile(r"^[0-9a-f]{64}$")
BRAND_COLOR_PATTERN = re.compile(
    r"^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{4}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$"
)
URI_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:\S+$")

ALLOWED_INSTALL_KINDS = {"bundle", "config"}
ALLOWED_TRANSPORTS = {"stdio", "http", "sse", "streamable-http"}
ALLOWED_RUNTIMES = {"python", "node"}
ALLOWED_AUTH_STRATEGIES = {"none", "env", "oauth"}
ALLOWED_TRUST = {"verified", "community", "unverified"}
ALLOWED_STABILITY = {"experimental", "beta", "stable", "deprecated"}
ALLOWED_ICON_TYPES = {"name", "svg"}

ALLOWED_TOP_LEVEL_FIELDS: frozenset[str] = frozenset({
    "schema_version", "description", "updated_at", "items",
})

ALLOWED_ITEM_FIELDS: frozenset[str] = frozenset({
    "id", "name", "display_name", "description", "version",
    "download_url", "checksum_sha256",
    "brand_color", "icon", "icon_type",
    "author", "author_url", "homepage", "developer",
    "repository_url", "license", "docs_url",
    "install_kind", "transport", "runtime", "auth_strategy",
    "required_env_keys", "server_url", "command_preview", "tools_preview",
    "tags", "trust", "stability", "release_date", "deprecation_message",
    "install_warnings",
})

ALLOWED_DEVELOPER_FIELDS: frozenset[str] = frozenset({
    "name", "url", "email", "avatar_url", "github_username", "verified",
})

STRING_ARRAY_FIELDS = ("tags", "tools_preview", "required_env_keys", "install_warnings")


def _supports_colour() -> bool:
    if sys.platform == "win32":
        return sys.stdout.isatty() and "ANSICON" in os.environ
    return sys.stdout.isatty()

_RED = "\033[31m" if _supports_colour() else ""
_GREEN = "\033[32m" if _supports_colour() else ""
_YELLOW = "\033[33m" if _supports_colour() else ""
_DIM = "\033[2m" if _supports_colour() else ""
_RESET = "\033[0m" if _supports_colour() else ""


class CatalogValidator:
    """Accumulate every error in one pass, then report them together."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def _err(self, message: str) -> None:
        self.errors.append(message)

    def _warn(self, message: str) -> None:
        self.warnings.append(message)

    def validate_file(self) -> bool:
        if not CATALOG_PATH.is_file():
            self._err(f"catalog.json not found at {CATALOG_PATH}")
            return False
        try:
            raw = CATALOG_PATH.read_text(encoding="utf-8")
        except OSError as exc:
            self._err(f"Could not read catalog.json: {exc}")
            return False
        if raw and not raw.endswith("\n"):
            self._err("catalog.json does not end with a newline (CI rejects this).")
        if "\r" in raw:
            self._err("catalog.json contains CRLF line endings. Use LF only.")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            self._err(f"catalog.json is not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})")
            return False
        if not isinstance(payload, dict):
            self._err(f"catalog.json root must be a JSON object, got {type(payload).__name__}")
            return False
        self._validate_top_level(payload)
        return not self.errors

    def _validate_top_level(self, payload: dict[str, Any]) -> None:
        unknown = set(payload) - ALLOWED_TOP_LEVEL_FIELDS
        if unknown:
            self._err(f"catalog.json contains unknown top-level field(s) {sorted(unknown)}. Allowed: {sorted(ALLOWED_TOP_LEVEL_FIELDS)}")
        version = payload.get("schema_version")
        if version is None:
            self._err("catalog.json is missing required field 'schema_version'")
        elif not isinstance(version, int):
            self._err(f"'schema_version' must be an integer, got {type(version).__name__}")
        elif version not in SUPPORTED_SCHEMA_VERSIONS:
            self._err(f"Unsupported 'schema_version' {version}. Supported: {sorted(SUPPORTED_SCHEMA_VERSIONS)}")
        for opt in ("description", "updated_at"):
            val = payload.get(opt)
            if val is not None and not isinstance(val, str):
                self._err(f"'{opt}' must be a string, got {type(val).__name__}")
        items = payload.get("items")
        if items is None:
            self._err("catalog.json is missing required field 'items'")
            return
        if not isinstance(items, list):
            self._err(f"'items' must be a JSON array, got {type(items).__name__}")
            return
        if len(items) == 0:
            self._warn("catalog.json contains zero items (valid, but PELDRUN falls back to its built-in catalog).")
        seen_ids: set[str] = set()
        for index, item in enumerate(items):
            self._validate_item(item, index, seen_ids)

    def _validate_item(self, item: Any, index: int, seen_ids: set[str]) -> None:
        label = f"items[{index}]"
        if not isinstance(item, dict):
            self._err(f"{label} must be a JSON object, got {type(item).__name__}")
            return
        unknown = set(item) - ALLOWED_ITEM_FIELDS
        if unknown:
            self._err(f"{label}: unknown field(s) {sorted(unknown)}. Allowed: {sorted(ALLOWED_ITEM_FIELDS)}")

        raw_id = item.get("id")
        if not isinstance(raw_id, str) or not raw_id:
            self._err(f"{label}.id must be a non-empty string")
        else:
            label = f"items[{index}] (id={raw_id!r})"
            if not EXTENSION_ID_PATTERN.match(raw_id):
                self._err(f"{label}.id must match {EXTENSION_ID_PATTERN.pattern}, got {raw_id!r}")
            if raw_id in seen_ids:
                self._err(f"{label}.id is a duplicate")
            else:
                seen_ids.add(raw_id)

        name = item.get("name")
        if not isinstance(name, str) or not name:
            self._err(f"{label}.name must be a non-empty string")

        for opt in ("display_name", "description", "release_date", "deprecation_message", "server_url", "command_preview"):
            self._optional_string(item, opt, label)

        version = item.get("version")
        if not isinstance(version, str) or not version:
            self._err(f"{label}.version must be a non-empty string")
        elif not VERSION_PATTERN.match(version):
            self._err(f"{label}.version must be semver (e.g. '1.0.0'), got {version!r}")

        self._enum(item, "install_kind", ALLOWED_INSTALL_KINDS, label, default="bundle")
        self._enum(item, "transport", ALLOWED_TRANSPORTS, label, default="stdio")
        self._enum(item, "auth_strategy", ALLOWED_AUTH_STRATEGIES, label, default="none")
        self._enum(item, "trust", ALLOWED_TRUST, label, default="unverified")
        self._enum(item, "stability", ALLOWED_STABILITY, label, default="stable")
        self._enum(item, "icon_type", ALLOWED_ICON_TYPES, label, nullable=True)

        runtime = item.get("runtime")
        if runtime is not None and runtime not in ALLOWED_RUNTIMES:
            self._err(f"{label}.runtime must be one of {sorted(ALLOWED_RUNTIMES)} or null, got {runtime!r}")

        download_url = item.get("download_url")
        if download_url is not None:
            if not isinstance(download_url, str) or not download_url:
                self._err(f"{label}.download_url must be a non-empty string or null")
            elif not download_url.startswith("https://"):
                self._err(f"{label}.download_url must use https://, got {download_url!r}")

        checksum = item.get("checksum_sha256")
        if checksum is not None:
            if not isinstance(checksum, str) or not checksum:
                self._err(f"{label}.checksum_sha256 must be a non-empty string or null")
            elif not SHA256_HEX_PATTERN.match(checksum):
                self._err(f"{label}.checksum_sha256 must be a 64-character lowercase hex digest, got {checksum!r}")

        has_url = isinstance(download_url, str) and bool(download_url)
        has_hash = isinstance(checksum, str) and bool(checksum)
        if has_url and not has_hash:
            self._err(f"{label}: download_url is set but checksum_sha256 is missing (supply-chain integrity requirement).")
        elif has_hash and not has_url:
            self._err(f"{label}: checksum_sha256 is set but download_url is missing. Publish both, or set both to null.")

        self._optional_string(item, "author", label)
        self._optional_uri(item, "author_url", label)
        self._optional_uri(item, "homepage", label)
        self._optional_uri(item, "docs_url", label)
        self._validate_developer(item.get("developer"), label)

        repository_url = item.get("repository_url")
        if repository_url is not None:
            if not isinstance(repository_url, str) or not repository_url:
                self._err(f"{label}.repository_url must be a non-empty string or null")
            elif not repository_url.startswith("https://"):
                self._err(f"{label}.repository_url must use https://, got {repository_url!r}")

        license_id = item.get("license")
        if license_id is not None and (not isinstance(license_id, str) or not license_id):
            self._err(f"{label}.license must be a non-empty string or null")

        brand_color = item.get("brand_color")
        if brand_color is not None and (not isinstance(brand_color, str) or not BRAND_COLOR_PATTERN.match(brand_color)):
            self._err(f"{label}.brand_color must be a hex colour like '#3B82F6', got {brand_color!r}")

        icon = item.get("icon")
        if icon is not None and (not isinstance(icon, str) or not icon):
            self._err(f"{label}.icon must be a non-empty string or null")

        for field in STRING_ARRAY_FIELDS:
            value = item.get(field)
            if value is None:
                continue
            if not isinstance(value, list):
                self._err(f"{label}.{field} must be a JSON array")
            else:
                for i, element in enumerate(value):
                    if not isinstance(element, str):
                        self._err(f"{label}.{field}[{i}] must be a string, got {type(element).__name__}")

    def _enum(self, item, field, allowed, label, *, default=None, nullable=False):
        value = item.get(field)
        if value is None:
            if nullable or default is not None:
                return
            return
        if value not in allowed:
            self._err(f"{label}.{field} must be one of {sorted(allowed)}, got {value!r}")

    def _optional_string(self, item, field, label):
        value = item.get(field)
        if value is not None and not isinstance(value, str):
            self._err(f"{label}.{field} must be a string or null, got {type(value).__name__}")

    def _optional_uri(self, item, field, label):
        value = item.get(field)
        if value is None:
            return
        if not isinstance(value, str):
            self._err(f"{label}.{field} must be a string or null, got {type(value).__name__}")
            return
        if not URI_PATTERN.match(value):
            self._err(f"{label}.{field} must be a valid URI, got {value!r}")
        elif not value.lower().startswith(("https://", "http://")):
            self._warn(f"{label}.{field} uses a non-HTTP scheme; the UI expects http(s), got {value!r}")

    def _validate_developer(self, developer, label):
        if developer is None:
            return
        if not isinstance(developer, dict):
            self._err(f"{label}.developer must be a JSON object or null, got {type(developer).__name__}")
            return
        unknown = set(developer) - ALLOWED_DEVELOPER_FIELDS
        if unknown:
            self._err(f"{label}.developer contains unknown field(s) {sorted(unknown)}. Allowed: {sorted(ALLOWED_DEVELOPER_FIELDS)}")
        dev_name = developer.get("name")
        if dev_name is not None and (not isinstance(dev_name, str) or not dev_name):
            self._err(f"{label}.developer.name must be a non-empty string")
        for url_field in ("url", "avatar_url"):
            val = developer.get(url_field)
            if val is not None and (not isinstance(val, str) or not URI_PATTERN.match(val)):
                self._err(f"{label}.developer.{url_field} must be a valid URI, got {val!r}")
        for str_field in ("email", "github_username"):
            val = developer.get(str_field)
            if val is not None and not isinstance(val, str):
                self._err(f"{label}.developer.{str_field} must be a string")
        verified = developer.get("verified")
        if verified is not None and not isinstance(verified, bool):
            self._err(f"{label}.developer.verified must be a boolean")

    def report(self) -> int:
        if self.warnings:
            print(f"{_YELLOW}Warnings:{_RESET}")
            for w in self.warnings:
                print(f"  {_YELLOW}~{_RESET} {w}")
            print()
        if self.errors:
            print(f"{_RED}Errors:{_RESET}")
            for e in self.errors:
                print(f"  {_RED}x{_RESET} {e}")
            print()
            print(f"{_RED}FAILED{_RESET}: {len(self.errors)} error(s), {len(self.warnings)} warning(s).")
            return 1
        print(f"{_GREEN}OK{_RESET}: catalog.json is valid ({len(self.warnings)} warning(s)).")
        return 0


def main() -> int:
    print(f"{_DIM}Validating {CATALOG_PATH}{_RESET}")
    validator = CatalogValidator()
    validator.validate_file()
    return validator.report()


if __name__ == "__main__":
    sys.exit(main())

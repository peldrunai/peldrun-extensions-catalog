#!/usr/bin/env python3
# scripts/import_catalog_entry.py
"""
Fetch a remote catalog-entry.json and merge it into the local catalog.

Designed for the PELDRUN extension catalog repository. Add a new MCP
extension by pointing this script at its published catalog entry:

    python scripts/import_catalog_entry.py \
        --url https://github.com/OWNER/REPO/releases/download/v1.0.0/catalog-entry.json

Stdlib only. Bounded network. Atomic write. Idempotent (replace by id).

Exit codes: 0 success, 1 bad args, 2 fetch failed, 3 invalid entry, 4 catalog/write failed.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Sequence

DEFAULT_CATALOG_PATH = Path("catalog.json")
FETCH_TIMEOUT_SECONDS = 30.0
MAX_ENTRY_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3

USER_AGENT = (
    "peldrun-extensions-catalog-importer/1.0 "
    "(+https://github.com/peldrunai/peldrun-extensions-catalog)"
)


def _fetch_json(url: str) -> Dict[str, Any]:
    """Download ``url`` and parse it as JSON. Raises RuntimeError on failure."""
    if not url.lower().startswith(("http://", "https://")):
        raise RuntimeError(f"URL scheme must be http or https, got {url!r}")

    class _LimitedRedirect(urllib.request.HTTPRedirectHandler):
        max_repeats = MAX_REDIRECTS
        max_redirections = MAX_REDIRECTS

    opener = urllib.request.build_opener(_LimitedRedirect())
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    try:
        with opener.open(request, timeout=FETCH_TIMEOUT_SECONDS) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            if status != 200:
                raise RuntimeError(f"HTTP {status} from {url}")
            chunks = []
            total = 0
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_ENTRY_BYTES:
                    raise RuntimeError(f"Entry exceeds {MAX_ENTRY_BYTES} bytes (aborted at {total}).")
                chunks.append(chunk)
            raw = b"".join(chunks)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} from {url}: {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not fetch {url}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"Fetch timed out after {FETCH_TIMEOUT_SECONDS:.0f}s: {url}") from exc
    except Exception as exc:
        raise RuntimeError(f"Fetch failed for {url}: {exc}") from exc

    try:
        return json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"Entry is not valid UTF-8: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Entry is not valid JSON: {exc}") from exc


def _validate_entry(entry: Any) -> Dict[str, Any]:
    """Ensure the parsed entry is a single catalog entry with a non-empty ``id``.

    Accepts two shapes:
      1. A single entry object:  {"id": "...", "version": "...", ...}
      2. A full catalog object:  {"schema_version": 1, "items": [{...}, ...]}
         In this case the first item is extracted. This tolerates publishers
         that accidentally upload the entire catalog file instead of a single
         catalog-entry.json.
    """
    if not isinstance(entry, dict):
        raise RuntimeError(f"Entry must be a JSON object, got {type(entry).__name__}")

    # Shape 2: full catalog -> extract the first item.
    items = entry.get("items")
    if isinstance(items, list):
        if not items:
            raise RuntimeError("Entry contains an empty 'items' array.")
        first = items[0]
        if not isinstance(first, dict):
            raise RuntimeError("First item in 'items' must be a JSON object.")
        entry = first

    # Shape 1 (or extracted): validate the single entry.
    entry_id = entry.get("id")
    if not isinstance(entry_id, str) or not entry_id.strip():
        raise RuntimeError("Entry is missing a non-empty string 'id' field.")
    return entry


def _sanitize_items(items: list) -> list:
    """Flatten nested catalog objects and drop invalid items to self-heal corrupted files."""
    clean_items = []
    for item in items:
        if not isinstance(item, dict):
            continue
        # If this item is a nested catalog, extract its items recursively
        if "items" in item and isinstance(item["items"], list):
            clean_items.extend(_sanitize_items(item["items"]))
        # Keep only valid extension entries
        elif isinstance(item.get("id"), str) and item["id"].strip():
            clean_items.append(item)
    return clean_items


def _load_catalog(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        raise RuntimeError(f"Catalog not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Catalog at {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"Catalog at {path} must be a JSON object.")
    if "items" not in data or not isinstance(data["items"], list):
        raise RuntimeError(f"Catalog at {path} has no 'items' array.")

    # Sanitize: flatten nested catalogs and remove invalid entries
    data["items"] = _sanitize_items(data["items"])
    return data


def _write_catalog(path: Path, data: Dict[str, Any]) -> None:
    serialized = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(serialized, encoding="utf-8", newline="\n")
        tmp.replace(path)
    except OSError as exc:
        raise RuntimeError(f"Could not write {path}: {exc}") from exc


def _merge(catalog: Dict[str, Any], entry: Dict[str, Any], *, touch_timestamp: bool) -> str:
    """Merge entry into catalog['items']; return 'replaced' or 'added'."""
    entry_id = entry["id"]
    original_items = catalog["items"]

    # Filter out ALL existing entries with the same ID to prevent duplicates
    new_items = [
        item for item in original_items
        if not (isinstance(item, dict) and item.get("id") == entry_id)
    ]

    replaced = len(new_items) < len(original_items)

    # Append the new entry
    new_items.append(entry)
    catalog["items"] = new_items

    if touch_timestamp:
        catalog["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    return "replaced" if replaced else "added"


def _parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch a remote catalog-entry.json and merge it into catalog.json."
    )
    parser.add_argument("--url", required=True, help="Direct URL to a catalog-entry.json file.")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG_PATH, help=f"Catalog file to update (default: {DEFAULT_CATALOG_PATH}).")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and merge in memory; do not write.")
    parser.add_argument("--no-touch-timestamp", action="store_true", help="Do not update 'updated_at'.")
    return parser.parse_args(argv)


def main(argv: Sequence[str]) -> int:
    args = _parse_args(argv)
    url = args.url.strip()
    if not url:
        print("error: --url must not be empty", file=sys.stderr)
        return 1
    catalog_path = Path(args.catalog).resolve()
    print(f"Fetching: {url}")
    try:
        entry = _fetch_json(url)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        entry = _validate_entry(entry)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    try:
        catalog = _load_catalog(catalog_path)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 4

    action = _merge(catalog, entry, touch_timestamp=not args.no_touch_timestamp)
    print()
    print(f"Entry id:        {entry['id']}")
    print(f"Entry version:   {entry.get('version', '?')}")
    if entry.get("checksum_sha256"):
        print(f"SHA-256:         {entry['checksum_sha256'][:16]}...")
    if entry.get("download_url"):
        print(f"Download URL:    {entry['download_url']}")
    print()
    print(f"Action:          {action}")
    print(f"Catalog:         {catalog_path}")
    print(f"Total items:     {len(catalog['items'])}")
    if args.dry_run:
        print()
        print("Dry run -- no files were written.")
        return 0
    try:
        _write_catalog(catalog_path, catalog)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 4
    print()
    print("Wrote catalog.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
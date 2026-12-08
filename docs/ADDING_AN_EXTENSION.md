
# Adding an Extension to the Catalog

The catalog carries **metadata only**. The ZIP archive lives elsewhere —
by convention, as a GitHub Release asset on the extension's own repository.

## Prerequisites

1. A published ZIP of the MCP bundle, with `manifest.json` at its root
   (or inside a single top-level folder — both layouts are accepted).
2. The SHA-256 checksum of that exact ZIP.
3. The manifest fields the catalog item mirrors: `id`, `name`, `version`,
   `transport`, `install_kind`, and (for config servers) `server_url` or
   `command_preview`.

## Step 1 — Build the ZIP

The bundle must contain a `manifest.json` declaring `type: "mcp_server"`.
Config-only servers (remote URL or npx/uvx command) ship a manifest-only
ZIP; code bundles ship their modules plus `requirements.txt` / `package.json`.

```bash
unzip -l dist/my-extension-1.0.0.zip | head -20   # manifest.json must be present
```

## Step 2 — Compute the SHA-256

```bash
sha256sum dist/my-extension-1.0.0.zip                       # Linux / macOS
Get-FileHash -Algorithm SHA256 dist\my-extension-1.0.0.zip  # Windows PowerShell
```

Save the 64-character lowercase hex string.

## Step 3 — Publish the ZIP as a GitHub Release

```bash
gh release create v1.0.0 --repo OWNER/REPO \
  --title "My Extension v1.0.0" --notes "Initial release" \
  dist/my-extension-1.0.0.zip
```

The direct download URL will be:
`https://github.com/OWNER/REPO/releases/download/v1.0.0/my-extension-1.0.0.zip`

Do NOT use `/archive/refs/tags/...` (source tree, non-deterministic) or raw URLs.

## Step 4 — Create catalog-entry.json (for automated import)

Publish a `catalog-entry.json` alongside the ZIP as a release asset:

```json
{
  "id": "my_extension",
  "name": "My Extension",
  "display_name": "My Extension MCP",
  "description": "What this extension does.",
  "version": "1.0.0",
  "install_kind": "bundle",
  "transport": "stdio",
  "runtime": "python",
  "auth_strategy": "none",
  "download_url": "https://github.com/OWNER/REPO/releases/download/v1.0.0/my-extension-1.0.0.zip",
  "checksum_sha256": "<64-hex>",
  "author": "Your Name",
  "license": "MIT",
  "tags": ["example"],
  "trust": "community",
  "stability": "stable",
  "install_warnings": ["Ships executable code and installs dependencies at install time."]
}
```

## Step 5 — Import (automated) or edit (manual)

**Automated:** Actions tab → "Import Extension to Catalog" → Run workflow →
paste the `catalog-entry.json` URL. It merges and opens a PR.

```bash
gh workflow run import-extension.yml \
  -f entry_url="https://github.com/OWNER/REPO/releases/download/v1.0.0/catalog-entry.json" \
  -f extension_id="my_extension"
```

**Manual:** append the entry to `catalog.json` under `items`.

### Preview-only items

Set both `download_url` and `checksum_sha256` to `null`. PELDRUN shows a
Preview badge with a disabled Install button.

## Step 6 — Validate, changelog, PR

```bash
python scripts/validate.py        # must return 0
```

Add a `docs/CHANGELOG.md` entry, commit, push, open a PR. CI blocks merge on failure.

## Updating / removing

- **Update:** publish a new ZIP + hash, update `version` / `download_url` /
  `checksum_sha256` on the existing item (do not duplicate the id).
- **Remove:** set both integrity fields to null (demote to preview), or delete
  the item. Existing installations on user machines are never affected.

## Common mistakes

| Symptom | Cause | Fix |
|---|---|---|
| "Preview only" despite installable intent | checksum missing/malformed | 64 lowercase hex chars |
| Install fails "checksum mismatch" | ZIP re-uploaded after recording hash | recompute SHA-256 |
| CI fails CRLF / whitespace | Windows editor settings | use LF, trim trailing whitespace |
| Install fails HTTP 404 | release deleted / wrong tag | verify the URL in a browser |
```

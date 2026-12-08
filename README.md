# PELDRUN Extension Catalog

> The official machine-readable catalog of MCP Extensions for PELDRUN.

This repository hosts a single JSON file — `catalog.json` — that PELDRUN
instances fetch over HTTPS to discover installable MCP extensions. It is
the remote companion to the built-in catalog shipped inside every PELDRUN
backend (`backend/omweb/extensions/catalog/builtin_catalog.json`).

---

## How PELDRUN uses this repository

Remote fetching is opt-in via one environment variable:

```bash
export PELDRUN_EXTENSION_CATALOG_URL="https://raw.githubusercontent.com/peldrunai/peldrun-extensions-catalog/main/catalog.json"

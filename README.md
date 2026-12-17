# AI Workspace — Version Changelog & Known Issues

A local AI agent loop powered by Ollama, SearXNG, and a Docker-sandboxed zsh environment with a transparent liquid glass web interface on port `8001`.
Linux compat verified as I once too was a linux user until ~3 weeks ago when I got my mac.

---

## Version History & Problems Resolved

### v1 — Initial Prototype (Insecure Release)
* **Problems:**
  * Included an insecure fallback that ran shell commands directly on the macOS host if Docker failed.
  * Hardcoded path to `~/AI_Workspace`, breaking when the folder was renamed.
  * `list_dir` and `read_file` could not inspect nested subfolders properly.
  * Included a buggy multi-session sidebar and redundant `/think` UI toggle.

### v2 — First Secure Release (`AI_Workspace-v2`)
* **Fixes:** Removed the buggy sessions sidebar in favor of a single chat with a **Reset Chat** button; removed the `/think` button while keeping automatic `<think>` block parsing.
* **Problems:**
  * Still hardcoded `~/AI_Workspace`, causing a path mismatch after renaming the directory to `~/AI-Workspace` or anything else.
  * The AI could not traverse into subdirectories (`list_dir` and path resolution failed on nested folders).
  * Folders in the UI file tree were static and could not be expanded.

### v3 — Dynamic Path & Expandable Folders (`AI-Workspace-v3`)
* **Fixes:** Switched `WORKSPACE` to `Path(__file__).resolve().parent` for dynamic path resolution while some tools were mistakenly hardcoded so it still required `~/AI_Workspace`; updated `safe_resolve` and `list_dir` to support nested subdirectories; made folder icons clickable in the web UI to expand/collapse subfolders.
* **Problems:**
  * macOS `.DS_Store` metadata files showed up in `/api/directory` and AI `list_dir` tool outputs, confusing the model during file operations.

### v4 — `.DS_Store` Filtering (`AI-Workspace-v4`)
* **Fixes:** Filtered `.DS_Store` out of `/api/directory`, `list_dir`, and `read_file`.
* **Problems:**
  * Used a standalone `Dockerfile` managed manually inside `server.py`. When the workspace folder was renamed, the pre-existing `ai-workspace-shell` container kept mounting the old `~/AI_Workspace/root` directory, causing `list_dir` (host view) and `shell` (container view) to see different files.
  * Running the server required manually starting Python on the host rather than launching the full stack via Docker Compose.

### v5 — Docker Compose Unified Stack (`AI-Workspace-v5`)
* **Fixes:** Replaced the standalone `Dockerfile` with `docker-compose.yml` using relative bind mounts (`./root` mounted to both `/app/root` and `/workspace`), eliminating mount drift between tools and running `server.py` automatically on `docker compose up -d`.
* **Problems:**
  * `web_search` only returned short SearXNG result snippets and URLs, leaving the AI unable to read full webpage contents (such as Wikipedia articles or documentation pages).

### v6 — Full Webpage Reading (`AI-Workspace-v6` — Current)
* **Fixes:** Added the `visit_url` tool to fetch webpages, strip scripts/styles/HTML markup, and extract up to 35,000 characters of clean readable text; updated the system prompt and `web_search` description so the model follows up search results with `visit_url` when full page content is needed.
* **Remaining Caveats:**
  * If upgrading from v1–v4, any leftover `ai-workspace-shell` container must be removed once (`docker rm -f ai-workspace-shell`) before running `docker compose up -d`.
  * SearXNG must have `- json` enabled under `search.formats` in `settings.yml` so `web_search` does not receive a `403 Forbidden` response.
  * Because `server.py` now runs inside the Linux container, the `/api/talk` endpoint (which invokes macOS `say`) requires `HOST_SSH` or a host-side bridge to play audio on macOS.

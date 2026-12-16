# AI Workspace — Version Changelog & Known Issues

A local AI agent loop powered by Ollama, SearXNG, and a Docker-sandboxed zsh environment with a transparent liquid glass web interface on port `8001`.

---

## Version History & Problems Resolved

### v1 — Initial Prototype (Text / Copy-Paste Releases)
* **Problems:**
  * Copy-pasting raw code blocks from chat stripped leading indentation, broke empty brackets (`[]`), and corrupted HTML tags.
  * Included an insecure fallback that ran shell commands directly on the macOS host if Docker failed.
  * Hardcoded path to `~/AI_Workspace`, breaking when the folder was renamed.
  * `list_dir` and `read_file` could not inspect nested subfolders properly.
  * Included a buggy multi-session sidebar and redundant `/think` UI toggle.

### v2 — First Packaged Zip (`AI_Workspace-v2.zip`)
* **Fixes:** Packaged `server.py`, `index.html`, and `docker/Dockerfile` into a clean zip; removed the buggy sessions sidebar in favor of a single chat with a **Reset Chat** button; removed the `/think` button while keeping automatic `<think>` block parsing.
* **Problems:**
  * Still hardcoded `~/AI_Workspace`, causing a path mismatch after renaming the directory to `~/AI-Workspace`.
  * The AI could not traverse into subdirectories (`list_dir` and path resolution failed on nested folders).
  * Folders in the UI file tree were static and could not be expanded.

### v3 — Dynamic Path & Expandable Folders (`AI-Workspace-v3.zip`)
* **Fixes:** Switched `WORKSPACE` to `Path(__file__).resolve().parent` for dynamic path resolution; updated `safe_resolve` and `list_dir` to support nested subdirectories; made folder icons clickable in the web UI to expand/collapse subfolders.
* **Problems:**
  * macOS `.DS_Store` metadata files showed up in `/api/directory` and AI `list_dir` tool outputs, confusing the model during file operations.

### v4 — `.DS_Store` Filtering (`AI-Workspace-v4.zip`)
* **Fixes:** Filtered `.DS_Store` out of `/api/directory`, `list_dir`, and `read_file`.
* **Problems:**
  * Used a standalone `Dockerfile` managed manually inside `server.py`. When the workspace folder was renamed, the pre-existing `ai-workspace-shell` container kept mounting the old `~/AI_Workspace/root` directory, causing `list_dir` (host view) and `shell` (container view) to see different files.
  * Running the server required manually starting Python on the host rather than launching the full stack via Docker Compose.

### v5 — Docker Compose Unified Stack (`AI-Workspace-v5.zip` — Current)
* **Fixes:** Replaced the standalone `Dockerfile` with `docker-compose.yml` using relative bind mounts (`./root` mounted to both `/app/root` and `/workspace`), eliminating mount drift between tools and running `server.py` automatically on `docker compose up -d`.
* **Remaining Caveats:**
  * If upgrading from v1–v4, any leftover `ai-workspace-shell` container must be removed once (`docker rm -f ai-workspace-shell`) before running `docker compose up -d`.
  * Because `server.py` now runs inside the Linux container, the `/api/talk` endpoint (which invokes macOS `say`) requires `HOST_SSH` or a host-side bridge to play audio on macOS.

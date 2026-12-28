# AI Workspace — Install

Docker Desktop (Windows/macOS) or Docker Engine + Compose (Linux) is required.

**macOS / Linux** — download the Compose file, then start the app:

```bash
curl -fsSL https://raw.githubusercontent.com/Seyed-A/AI-Workspace/main/AI-Workspace-v8/docker-compose.yml -o docker-compose.yml
docker compose -f docker-compose.yml up -d
```

**Windows PowerShell**:

```powershell
Invoke-WebRequest -Uri "https://raw.githubusercontent.com/Seyed-A/AI-Workspace/main/AI-Workspace-v8/docker-compose.yml" -OutFile "docker-compose.yml"
docker compose -f docker-compose.yml up -d
```

Open **http://localhost:8001** in your browser.

To update later, run the same download command again, then:

```bash
docker compose -f docker-compose.yml up -d --pull always
```

Your workspace files are stored in a persistent Docker volume and survive container recreation.

---

## Version Changelog & Known Issues

A local AI agent loop powered by Ollama, SearXNG, and a Docker-sandboxed zsh environment with a transparent liquid glass web interface on port `8001`.
Linux compat verified as I once too was a linux user until ~3 weeks ago when I got my mac. Windows may work but there is no verified compat. As of V7, they all work on windows.

IF FIRST TIME DOWNLOADING; DOWNLOAD V7 OR NEWER AS REST HAVE MAJOR ISSUES OR INSECURITIES. ALL CONFIG IS IN `server.py`. PORT USED FOR INTERNAL SERVER IS SAME PORT SERVING HTML.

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
  * The AI only had `web_search` (which returned short SearXNG snippets) and could not open or read the full text of webpages.

### v6 — Full Webpage Reading (`AI-Workspace-v6`)
* **Fixes:** Added the `visit_url` tool to fetch URLs and strip HTML tags into clean readable text.
* **Problems:**
  * Repeatedly fetching the same URL hit external rate limits (e.g., `429 Too Many Requests` on Wikipedia due to generic browser User-Agent strings and uncached repeat requests).

### v7 — Cached HTML, File Management & Descriptive User-Agent (`AI-Workspace-v7`)
* **Fixes:**
  * Updated `visit_url` to save downloaded HTML files directly into `./root` (named `<slug>_<hash>.html`) and read from the local cached file on subsequent calls instead of re-requesting the site.
  * Added a compliant descriptive `User-Agent` header (`AIWorkspaceBot/1.0`) so Wikipedia and similar sites allow full article downloads without `429` blocks.
  * Added an **×** delete control beside files and folders in the sidebar, including items inside expanded subfolders.
  * Normal clicking a delete control asks for confirmation; **Shift-clicking** deletes immediately without a confirmation prompt.
  * Folder deletion is recursive, so it permanently removes the selected folder and everything inside it. The backend restricts deletion to paths inside the workspace.
  * Changed upload notices to be appended as readable plain text to the end of the user's query, rather than being carried as a separate custom message field. The browser-to-server request itself still uses JSON for the Flask API.
  * Fixed file inspection for uploaded archives: `read_file` recognises ZIP/JAR files and returns a bounded file listing plus common mod/package metadata (for example, `fabric.mod.json` or `mods.toml`) instead of decoding binary archive data as text.
  * Added binary-file detection so non-text files are reported as binary rather than being dumped into the model context.
  * Limited ordinary text-file reads to 40,000 characters, with a truncation notice for larger files.
  * Added structured JSON error responses for chat failures, including Ollama timeouts, HTTP errors, connection errors, and unexpected backend exceptions. This prevents an HTML Flask error page from being mistaken for a JSON chat response and exposes a more useful error message in the UI.
* **Problems:**
  * Deletion is permanent; there is no recycle bin or undo.
  * If upgrading from v1–v4, any leftover `ai-workspace-shell` container must be removed once (`docker rm -f ai-workspace-shell`) before running `docker compose up -d`.
### v8 — Live text (`AI-Workspace-v8` — Current)
* **Fixes:**
  * Made the text show up live so you know what you are actually waiting for
* **Remaining Caveats:**
  * Thinking does not show up live as I do not know how to implement that.

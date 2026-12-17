# AI Workspace — Setup Guide

Complete setup instructions for running **AI Workspace (v5)** with Ollama, SearXNG, and Docker Compose on macOS.

---

## Prerequisites

1. **Docker Desktop** (or Colima) running on your Mac.
2. **Ollama** installed and running locally on port `11434`:
   ```zsh
   ollama serve
   ```
   *(Ensure at least one model with tool-calling support is pulled, e.g., `ollama pull qwen3.5:9b` or `ollama pull llama3.1`).*
3. **SearXNG** running in Docker on port `8080`.

---

## 1. Enable JSON Search in SearXNG

SearXNG blocks `format=json` requests (`403 Forbidden`) by default. Enable JSON output in your SearXNG `settings.yml`:

1. Open your SearXNG `settings.yml` file (mounted to `/etc/searxng/settings.yml` inside your SearXNG container).
2. Under `search:`, add `json` to `formats`:
   ```yaml
   search:
     formats:
       - html
       - json
   ```
3. *(Optional)* Disable rate limiting for local API calls under `server:`:
   ```yaml
   server:
     limiter: false
   ```
4. Restart the SearXNG container:
   ```zsh
   docker restart searxng
   ```
5. Verify JSON search works:
   ```zsh
   curl "http://localhost:8080/search?q=test&format=json"
   ```

---

## 2. Extract & Configure AI Workspace

1. Extract `AI-Workspace-v6.zip` into your workspace directory (e.g., `~/AI-Workspace`):
   ```zsh
   mkdir -p ~/AI-Workspace/root
   unzip AI-Workspace-v6.zip -d ~/AI-Workspace
   cd ~/AI-Workspace
   ```
2. If upgrading from an older version (v1–v4), remove any leftover standalone container so Docker Compose can claim the name:
   ```zsh
   docker rm -f ai-workspace-shell
   ```

---

## 3. Start the Server

Launch the workspace with Docker Compose:
```zsh
docker compose up -d
```

* **Web UI:** Open `http://localhost:8001` in your browser.
* **Sandboxed Filesystem:** Everything the AI sees as `/workspace` maps directly to your root folder e.g. `~/AI-Workspace/root`.
* **View Logs:**
  ```zsh
  docker logs -f ai-workspace-shell
  ```
* **Stop Server:**
  ```zsh
  docker compose down
  ```

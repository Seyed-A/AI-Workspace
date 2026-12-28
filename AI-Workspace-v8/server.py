#!/usr/bin/env python3
import hashlib
import html as html_lib
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from flask import Flask, Response, jsonify, request, stream_with_context
from flask_cors import CORS

WORKSPACE = Path(__file__).resolve().parent
ROOT_DIR = WORKSPACE / "root"
CHAT_FILE = WORKSPACE / ".active_chat.json"
MAX_TOOL_LIMIT = 10
WORKSPACE.mkdir(exist_ok=True)
ROOT_DIR.mkdir(exist_ok=True)

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://host.docker.internal:11434")
SEARX_URL = os.environ.get("SEARX_URL", "http://host.docker.internal:8080")
TALK_CMD = os.environ.get("AI_TALK_CMD", "say")
MAX_CONTEXT_TOKENS = 32768
PORT = int(os.environ.get("PORT", 8001))

DOCKER_CONTAINER = os.environ.get("SANDBOX_CONTAINER", "ai-workspace-shell")
IN_DOCKER = os.path.exists("/.dockerenv")

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "shell",
            "description": "Execute a zsh command inside the sandboxed container. Working directory is /workspace (mapped directly to the workspace root folder).",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to run"}
                },
                "required": ["command"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web via searXNG. Returns titles, URLs, and short snippets. Use visit_url to download and read the full page content of a URL.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "visit_url",
            "description": "Download a webpage's HTML file into the workspace root (cached locally so repeat visits don't hit rate limits) and extract its readable text content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full HTTP/HTTPS URL to fetch or read from local HTML cache"}
                },
                "required": ["url"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read text files from the workspace. For ZIP/JAR archives, inspect the archive listing and common mod/package metadata instead of dumping binary contents. Binary files are reported as binary.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path from root (e.g. 'folder/file.txt')"}
                },
                "required": ["path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write content to a file in the workspace root directory or any subfolder.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path from root (e.g. 'folder/file.txt')"},
                    "content": {"type": "string", "description": "File content"}
                },
                "required": ["path", "content"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "List contents of a directory or subdirectory within the workspace root.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path (e.g. 'subfolder' or 'a/b'), or empty string '' for root"}
                },
                "required": []
            }
        }
    }
]

def safe_resolve(rel_path: str = "") -> Path:
    if not rel_path or rel_path.strip() in (".", "/"):
        return ROOT_DIR.resolve()
    clean = rel_path.strip().lstrip("/")
    if clean.startswith("workspace/"):
        clean = clean[len("workspace/"):]
    elif clean == "workspace":
        clean = ""
    target = (ROOT_DIR / clean).resolve()
    root_resolved = ROOT_DIR.resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise ValueError("Access denied: Path escapes workspace root.")
    return target

def url_to_cache_filename(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    slug_base = f"{parsed.netloc}{parsed.path}".strip("/")
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", slug_base).strip("_")[:60] or "page"
    short_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:8]
    return f"{slug}_{short_hash}.html"

def extract_readable_text(raw_html: str) -> str:
    cleaned = re.sub(r"<(script|style|noscript|svg|iframe)[^>]*>.*?</\1>", " ", raw_html, flags=re.DOTALL | re.IGNORECASE)
    title_match = re.search(r"<title[^>]*>(.*?)</title>", cleaned, flags=re.DOTALL | re.IGNORECASE)
    title = html_lib.unescape(re.sub(r"<[^>]+>", "", title_match.group(1))).strip() if title_match else ""
    cleaned = re.sub(r"</(p|div|h[1-6]|li|tr|br|section|article)>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", cleaned)
    text = html_lib.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    text = "\n".join(line for line in lines if line)
    if title:
        return f"TITLE: {title}\n\n{text}"
    return text

def execute_in_sandbox(command: str) -> str:
    try:
        if IN_DOCKER:
            res = subprocess.run(
                ["zsh", "-c", command],
                cwd=str(ROOT_DIR.resolve()),
                capture_output=True, text=True, timeout=30
            )
        else:
            res = subprocess.run(
                ["docker", "exec", "-w", "/workspace", DOCKER_CONTAINER, "zsh", "-c", command],
                capture_output=True, text=True, timeout=30
            )
        out = (res.stdout + res.stderr).strip()
        return out[:50000] if out else "(Command completed with no output)"
    except subprocess.TimeoutExpired:
        return "Error: Command timed out (30s limit)."
    except Exception as e:
        return f"Sandbox Error: {str(e)}"

def inspect_archive(target: Path) -> str:
    """Return a compact archive listing and readable metadata without extracting files."""
    try:
        with zipfile.ZipFile(target) as archive:
            infos = [info for info in archive.infolist() if not info.is_dir()]
            lines = [
                f"Archive: {target.name}",
                f"Files: {len(infos)}",
                "Contents (first 80 files):"
            ]
            lines.extend(f"- {info.filename} ({info.file_size} bytes)" for info in infos[:80])
            if len(infos) > 80:
                lines.append(f"... {len(infos) - 80} more files omitted")

            metadata_names = {
                "fabric.mod.json", "quilt.mod.json", "mods.toml",
                "neoforge.mods.toml", "mcmod.info", "manifest.mf",
                "pack.mcmeta", "modrinth.index.json", "plugin.yml",
                "paper-plugin.yml", "bungee.yml", "velocity-plugin.json",
                "package.json", "pyproject.toml", "manifest.json"
            }
            candidates = [
                info for info in infos
                if Path(info.filename).name.lower() in metadata_names
            ]
            if candidates:
                lines.append("\nRelevant metadata:")
                total_chars = 0
                for info in candidates[:8]:
                    if info.file_size > 24_000:
                        lines.append(f"\n--- {info.filename} (skipped: metadata file is too large) ---")
                        continue
                    remaining = 36_000 - total_chars
                    if remaining <= 0:
                        lines.append("[Further metadata omitted due to output limit]")
                        break
                    raw = archive.read(info)
                    text = raw[:remaining].decode("utf-8", errors="replace")
                    lines.append(f"\n--- {info.filename} ---\n{text}")
                    total_chars += len(text)
            else:
                lines.append("\nNo common mod/package metadata file was found in this archive.")
            return "\n".join(lines)
    except (zipfile.BadZipFile, OSError) as exc:
        return f"Could not inspect archive {target.name}: {exc}"


def read_workspace_file(target: Path) -> str:
    """Read bounded text safely; never decode an entire binary file as chat text."""
    if zipfile.is_zipfile(target):
        return inspect_archive(target)

    with target.open("rb") as stream:
        sample = stream.read(8192)

    if b"\x00" in sample:
        return (
            f"{target.name} is a binary file ({target.stat().st_size} bytes), not a text file. "
            "Its contents were not dumped into the conversation."
        )
    if sample:
        printable = sum(byte in (9, 10, 13) or 32 <= byte <= 126 or byte >= 160 for byte in sample)
        if printable / len(sample) < 0.80:
            return (
                f"{target.name} appears to be a binary file ({target.stat().st_size} bytes). "
                "Its contents were not dumped into the conversation."
            )

    try:
        with target.open("r", encoding="utf-8") as stream:
            content = stream.read(40_000)
    except UnicodeDecodeError:
        return (
            f"{target.name} is not valid UTF-8 text ({target.stat().st_size} bytes). "
            "Its contents were not dumped into the conversation."
        )

    if target.stat().st_size > len(content.encode("utf-8")):
        content += "\n\n[File truncated after 40,000 characters.]"
    return content


def execute_tool(name: str, args: dict) -> str:
    try:
        if name == "shell":
            return execute_in_sandbox(args.get("command", ""))
        elif name == "web_search":
            query = args.get("query", "")
            url = f"{SEARX_URL}/search?q={urllib.parse.quote(query)}&format=json"
            req = urllib.request.Request(url, headers={"User-Agent": "AI-Workspace/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode())
            results = [
                {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")}
                for r in data.get("results", [])[:8]
            ]
            return json.dumps(results, indent=2) if results else "No search results found."
        elif name == "visit_url":
            url = args.get("url", "").strip()
            if not url.startswith(("http://", "https://")):
                url = "https://" + url
            cache_name = url_to_cache_filename(url)
            cache_path = safe_resolve(cache_name)

            if cache_path.is_file():
                raw = cache_path.read_text(encoding="utf-8", errors="replace")
                source_note = f"[Loaded from cached file: {cache_name}]"
            else:
                req = urllib.request.Request(
                    url,
                    headers={
                        # Descriptive User-Agent per Wikimedia/RFC guidelines so Wikipedia doesn't 429 block
                        "User-Agent": "AIWorkspaceBot/1.0 (https://localhost:8001; local-personal-agent) Python-urllib/3.11",
                        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        "Accept-Language": "en-US,en;q=0.9"
                    }
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    charset = resp.headers.get_content_charset() or "utf-8"
                    raw = resp.read().decode(charset, errors="replace")
                cache_path.write_text(raw, encoding="utf-8")
                source_note = f"[Downloaded and saved HTML to: {cache_name}]"

            readable = extract_readable_text(raw)
            if len(readable) > 35000:
                readable = readable[:35000] + "\n\n... [truncated due to length]"
            return f"{source_note}\n\n{readable}" if readable else f"{source_note}\n\n(Page returned no readable text)"
        elif name == "read_file":
            target = safe_resolve(args.get("path", ""))
            if not target.is_file() or target.name == ".DS_Store":
                return f"File not found: {args.get('path')}"
            return read_workspace_file(target)
        elif name == "write_file":
            target = safe_resolve(args.get("path", ""))
            content = args.get("content", "")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
            return f"Written {len(content)} bytes to {args.get('path')}"
        elif name == "list_dir":
            raw_path = args.get("path") or args.get("directory") or args.get("dir") or ""
            target = safe_resolve(raw_path)
            if not target.exists():
                return f"Directory not found: {raw_path}"
            if not target.is_dir():
                return f"Not a directory: {raw_path}"
            items = sorted(
                (p for p in target.iterdir() if p.name != ".DS_Store"),
                key=lambda p: (not p.is_dir(), p.name.lower())
            )
            entries = [f"{'[DIR]' if item.is_dir() else '[FILE]'} {item.name}" for item in items]
            return "\n".join(entries) if entries else "(empty directory)"
        return f"Unknown tool: {name}"
    except Exception as e:
        return f"Tool error ({name}): {str(e)}"

def call_ollama(model: str, messages: list, tools=None) -> dict:
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {"num_ctx": MAX_CONTEXT_TOKENS}
    }
    if tools:
        payload["tools"] = tools

    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.loads(resp.read().decode())

class IncrementalThoughtFilter:
    """Keep legacy <think> / [thinking] blocks out of the live answer stream."""
    MARKERS = ("<think>", "</think>", "[thinking]", "[/thinking]")

    def __init__(self):
        self.pending = ""
        self.in_thought = False
        self.thinking = ""

    def feed(self, chunk: str, final: bool = False) -> str:
        self.pending += chunk or ""
        visible = []

        while self.pending:
            lowered = self.pending.lower()
            marker = next((m for m in self.MARKERS if lowered.startswith(m)), None)
            if marker:
                self.in_thought = marker in ("<think>", "[thinking]")
                self.pending = self.pending[len(marker):]
                continue

            # A chunk may end in the middle of a marker. Keep that suffix until
            # the next network chunk so tag fragments are never shown to the user.
            if not final and any(m.startswith(lowered) for m in self.MARKERS):
                break

            char = self.pending[0]
            self.pending = self.pending[1:]
            if self.in_thought:
                self.thinking += char
            else:
                visible.append(char)

        return "".join(visible)


def stream_ollama(model: str, messages: list, tools=None):
    """Yield text deltas from Ollama, followed by its completed assistant message."""
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "options": {"num_ctx": MAX_CONTEXT_TOKENS}
    }
    if tools:
        payload["tools"] = tools

    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"}
    )
    assembled = {"role": "assistant", "content": "", "thinking": ""}
    with urllib.request.urlopen(req, timeout=300) as response:
        for raw_line in response:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            chunk = json.loads(line)
            part = chunk.get("message") or {}

            content_piece = part.get("content") or ""
            thinking_piece = part.get("thinking") or ""
            if content_piece:
                assembled["content"] += content_piece
                yield {"type": "model_delta", "content": content_piece}
            if thinking_piece:
                assembled["thinking"] += thinking_piece

            if part.get("tool_calls"):
                assembled["tool_calls"] = part["tool_calls"]
            if chunk.get("done"):
                break

    yield {"type": "model_done", "message": assembled}


def agent_loop_stream(model: str, messages: list):
    """Run the same tool-enabled agent loop while forwarding answer text live."""
    tool_log = []
    collected_thinking = []

    for iteration in range(MAX_TOOL_LIMIT):
        text_filter = IncrementalThoughtFilter()
        final_message = None

        for event in stream_ollama(model, messages, tools=TOOLS):
            if event["type"] == "model_delta":
                safe_text = text_filter.feed(event.get("content", ""))
                if safe_text:
                    yield {"type": "delta", "content": safe_text}
            else:
                final_message = event.get("message", {})

        # Flush any partial marker/text held at the end of the stream.
        remaining = text_filter.feed("", final=True)
        if remaining:
            yield {"type": "delta", "content": remaining}

        msg = final_message or {"role": "assistant", "content": ""}
        thought_text, clean_content = parse_thinking(
            msg.get("content", ""), msg.get("thinking", "")
        )
        if thought_text:
            collected_thinking.append(thought_text)

        tool_calls = msg.get("tool_calls") or []
        if tool_calls:
            messages.append(msg)
            for tool_call in tool_calls:
                function = tool_call.get("function", {})
                tool_name = function.get("name", "")
                tool_args = function.get("arguments", {})
                if isinstance(tool_args, str):
                    try:
                        tool_args = json.loads(tool_args)
                    except json.JSONDecodeError:
                        tool_args = {}
                result = execute_tool(tool_name, tool_args)
                tool_log.append({
                    "name": tool_name,
                    "args": tool_args,
                    "result": result[:1000],
                    "iteration": iteration + 1
                })
                messages.append({"role": "tool", "name": tool_name, "content": result})
            continue

        yield {
            "type": "complete",
            "content": clean_content,
            "thinking": "\n\n---\n\n".join(collected_thinking),
            "tool_calls": tool_log
        }
        return

    yield {
        "type": "complete",
        "content": "Reached maximum tool iterations.",
        "thinking": "\n\n---\n\n".join(collected_thinking),
        "tool_calls": tool_log
    }


def parse_thinking(raw_content: str, native_thinking: str = ""):
    thinking_parts = []
    if native_thinking:
        thinking_parts.append(native_thinking.strip())
    clean = raw_content
    for pattern in [r"<think>(.*?)</think>", r"\[thinking\](.*?)\[/thinking\]"]:
        matches = re.findall(pattern, clean, flags=re.DOTALL | re.IGNORECASE)
        for m in matches:
            thinking_parts.append(m.strip())
        clean = re.sub(pattern, "", clean, flags=re.DOTALL | re.IGNORECASE)
    return "\n\n".join(thinking_parts).strip(), clean.strip()

def agent_loop(model: str, messages: list):
    tool_log = []
    collected_thinking = []
    for i in range(MAX_TOOL_LIMIT):
        response = call_ollama(model, messages, tools=TOOLS)
        msg = response.get("message", {})
        thought_text, clean_content = parse_thinking(msg.get("content", ""), msg.get("thinking", ""))
        if thought_text:
            collected_thinking.append(thought_text)
        tool_calls = msg.get("tool_calls")
        if tool_calls:
            messages.append(msg)
            for tc in tool_calls:
                fn = tc.get("function", {})
                t_name = fn.get("name", "")
                t_args = fn.get("arguments", {})
                if isinstance(t_args, str):
                    try:
                        t_args = json.loads(t_args)
                    except json.JSONDecodeError:
                        t_args = {}
                result = execute_tool(t_name, t_args)
                tool_log.append({"name": t_name, "args": t_args, "result": result[:1000], "iteration": i + 1})
                messages.append({"role": "tool", "name": t_name, "content": result})
        else:
            return clean_content, "\n\n---\n\n".join(collected_thinking), tool_log
    return "Reached maximum tool iterations.", "\n\n---\n\n".join(collected_thinking), tool_log

def save_state(messages: list, model: str):
    data = {
        "updated": datetime.now().isoformat(),
        "model": model,
        "messages": messages
    }
    CHAT_FILE.write_text(json.dumps(data, indent=2))

def load_state():
    if CHAT_FILE.exists():
        try:
            return json.loads(CHAT_FILE.read_text())
        except Exception:
            pass
    return {"model": "", "messages": []}

app = Flask(__name__)
CORS(app)

@app.route("/")
def index():
    html_path = WORKSPACE / "index.html"
    return html_path.read_text() if html_path.exists() else ("index.html not found", 404)

@app.route("/api/models", methods=["GET"])
def api_models():
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=5) as resp:
            data = json.loads(resp.read().decode())
        return jsonify({"models": [m["name"] for m in data.get("models", [])]})
    except Exception as e:
        return jsonify({"models": [], "error": str(e)})

@app.route("/api/state", methods=["GET"])
def api_get_state():
    return jsonify(load_state())

@app.route("/api/reset", methods=["POST"])
def api_reset():
    if CHAT_FILE.exists():
        CHAT_FILE.unlink()
    return jsonify({"status": "reset"})

@app.route("/api/chat", methods=["POST"])
def api_chat():
    data = request.get_json(silent=True) or {}
    model = data.get("model")
    if not model:
        return jsonify({"error": "No Ollama model selected."}), 400

    messages = data.get("messages", [])
    system_prompt = (
        "You are a local AI agent operating inside a sandboxed zsh environment.\n"
        "Your working directory /workspace is mapped directly to the workspace root folder.\n"
        "Use relative paths (e.g. 'subfolder/file.txt') for read_file, write_file, and list_dir. You can inspect any subfolder inside the workspace, but cannot escape it.\n"
        "When read_file is used on a ZIP/JAR archive, it returns a file listing and selected metadata, not raw binary contents. For other binary files, it reports that the file is binary.\n"
        "You have access to web_search (via searXNG) and visit_url (which downloads HTML pages into root and reads from the cached HTML file)."
    )
    full_messages = [{"role": "system", "content": system_prompt}] + messages

    def generate_events():
        try:
            for event in agent_loop_stream(model, full_messages):
                if event.get("type") == "complete":
                    ui_messages = messages + [{
                        "role": "assistant",
                        "content": event.get("content", ""),
                        "thinking": event.get("thinking", ""),
                        "tool_calls": event.get("tool_calls", [])
                    }]
                    save_state(ui_messages, model)
                yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
        except TimeoutError:
            app.logger.exception("Ollama timed out while streaming /api/chat")
            error = {"type": "error", "error": "Ollama did not respond within 300 seconds. Check the Ollama logs and recent tool result size."}
            yield "data: " + json.dumps(error) + "\n\n"
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")[:2000]
            app.logger.exception("Ollama returned HTTP %s while streaming", exc.code)
            error = {"type": "error", "error": f"Ollama returned HTTP {exc.code}: {details}"}
            yield "data: " + json.dumps(error, ensure_ascii=False) + "\n\n"
        except urllib.error.URLError as exc:
            app.logger.exception("Could not reach Ollama while streaming")
            error = {"type": "error", "error": f"Could not reach Ollama: {exc.reason}"}
            yield "data: " + json.dumps(error, ensure_ascii=False) + "\n\n"
        except Exception as exc:
            app.logger.exception("Unexpected error in streaming /api/chat")
            error = {"type": "error", "error": f"Chat request failed: {exc}"}
            yield "data: " + json.dumps(error, ensure_ascii=False) + "\n\n"

    return Response(
        stream_with_context(generate_events()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )

@app.route("/api/upload", methods=["POST"])
def api_upload():
    if "file" not in request.files:
        return jsonify({"error": "No file provided"}), 400
    f = request.files["file"]
    if not f.filename:
        return jsonify({"error": "Empty filename"}), 400
    rel_dir = request.form.get("path", "").strip()
    dest_dir = safe_resolve(rel_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = safe_resolve(str(Path(rel_dir) / Path(f.filename).name))
    f.save(target)
    return jsonify({"status": "saved", "name": target.name})

@app.route("/api/delete", methods=["POST"])
def api_delete_file():
    data = request.get_json(silent=True) or {}
    rel_path = str(data.get("path", "")).strip()
    if not rel_path:
        return jsonify({"error": "A file path is required."}), 400

    try:
        # Resolve and validate the parent separately so deleting a symlink
        # removes the link itself rather than following it to its target.
        requested = Path(rel_path)
        if requested.is_absolute() or requested.name in ("", ".", ".."):
            return jsonify({"error": "Invalid file path."}), 400

        parent_rel = requested.parent.as_posix()
        parent = safe_resolve("" if parent_rel == "." else parent_rel)
        target = parent / requested.name

        if not target.exists() and not target.is_symlink():
            return jsonify({"error": "File not found."}), 404
        if target.is_dir():
            return jsonify({"error": "Folders cannot be deleted from this control."}), 400
        if not target.is_file():
            return jsonify({"error": "The selected item is not a file."}), 400

        target.unlink()
        return jsonify({"status": "deleted", "path": rel_path})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/directory", methods=["GET"])
def api_directory():
    rel_path = request.args.get("path", "")
    try:
        target = safe_resolve(rel_path)
        if not target.is_dir():
            return jsonify({"entries": [], "error": "Not a directory"}), 400
        items = sorted(
            (p for p in target.iterdir() if p.name != ".DS_Store"),
            key=lambda p: (not p.is_dir(), p.name.lower())
        )
        entries = [
            {
                "name": item.name,
                "path": item.relative_to(ROOT_DIR.resolve()).as_posix(),
                "type": "dir" if item.is_dir() else "file",
                "size": item.stat().st_size if item.is_file() else 0
            }
            for item in items
        ]
        return jsonify({"entries": entries})
    except Exception as e:
        return jsonify({"entries": [], "error": str(e)}), 400

@app.route("/api/talk", methods=["POST"])
def api_talk():
    data = request.get_json()
    text = data.get("text", "").strip()
    if not text:
        return jsonify({"status": "empty"})
    clean_speech = re.sub(r"[`*#_~>\[\]()]", "", text)
    try:
        if IN_DOCKER:
            ssh_host = os.environ.get("HOST_SSH")
            if ssh_host:
                subprocess.Popen(["ssh", "-o", "BatchMode=yes", ssh_host, TALK_CMD, clean_speech])
                return jsonify({"status": "speaking_via_host"})
            return jsonify({"status": "skipped_in_container", "note": "Run server on host or set HOST_SSH for macOS say"})
        subprocess.Popen([TALK_CMD, clean_speech])
        return jsonify({"status": "speaking"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

if __name__ == "__main__":
    print(f"AI Workspace running on http://localhost:{PORT}")
    print(f"Sandbox Root: {ROOT_DIR}")
    app.run(host="0.0.0.0", port=PORT, threaded=True)

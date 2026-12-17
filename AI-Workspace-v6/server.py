#!/usr/bin/env python3
import html as html_lib
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from flask import Flask, jsonify, request
from flask_cors import CORS

WORKSPACE = Path(__file__).resolve().parent
ROOT_DIR = WORKSPACE / "root"
CHAT_FILE = WORKSPACE / ".active_chat.json"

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
            "description": "Search the web via searXNG. Returns titles, URLs, and short snippets. Use visit_url to read the full page content of a URL.",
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
            "description": "Fetch and read the full text content of a webpage URL (e.g., a Wikipedia article or documentation page).",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full HTTP/HTTPS URL to visit and extract readable text from"}
                },
                "required": ["url"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file from the workspace root directory or any subfolder.",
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

def extract_readable_text(raw_html: str) -> str:
    # Remove script, style, noscript, svg, nav, footer tags
    cleaned = re.sub(r"<(script|style|noscript|svg|iframe)[^>]*>.*?</\1>", " ", raw_html, flags=re.DOTALL | re.IGNORECASE)
    # Extract title if present
    title_match = re.search(r"<title[^>]*>(.*?)</title>", cleaned, flags=re.DOTALL | re.IGNORECASE)
    title = html_lib.unescape(re.sub(r"<[^>]+>", "", title_match.group(1))).strip() if title_match else ""
    # Replace block tags with newlines for readable structure
    cleaned = re.sub(r"</(p|div|h[1-6]|li|tr|br|section|article)>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.IGNORECASE)
    # Strip remaining HTML tags
    text = re.sub(r"<[^>]+>", " ", cleaned)
    text = html_lib.unescape(text)
    # Normalize whitespace while keeping paragraph breaks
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
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
                }
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                charset = resp.headers.get_content_charset() or "utf-8"
                raw = resp.read().decode(charset, errors="replace")
            readable = extract_readable_text(raw)
            if len(readable) > 35000:
                readable = readable[:35000] + "\n\n... [truncated due to length]"
            return readable if readable else "(Page returned no readable text)"
        elif name == "read_file":
            target = safe_resolve(args.get("path", ""))
            if not target.is_file() or target.name == ".DS_Store":
                return f"File not found: {args.get('path')}"
            return target.read_text(errors="replace")[:100000]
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
    for i in range(10):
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
    data = request.get_json()
    model = data.get("model")
    if not model:
        return jsonify({"error": "No Ollama model selected."}), 400
    messages = data.get("messages", [])
    system_prompt = (
        "You are a local AI agent operating inside a sandboxed zsh environment.\n"
        "Your working directory /workspace is mapped directly to the workspace root folder.\n"
        "Use relative paths (e.g. 'subfolder/file.txt') for read_file, write_file, and list_dir. You can inspect any subfolder inside the workspace, but cannot escape it.\n"
        "You have access to web_search (via searXNG) and visit_url (to read the full content of any webpage URL)."
    )
    full_messages = [{"role": "system", "content": system_prompt}] + messages
    content, thinking, tool_log = agent_loop(model, full_messages)
    ui_messages = messages + [{"role": "assistant", "content": content, "thinking": thinking, "tool_calls": tool_log}]
    save_state(ui_messages, model)
    return jsonify({"content": content, "thinking": thinking, "tool_calls": tool_log})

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

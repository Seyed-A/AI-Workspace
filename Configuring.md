## Configuring:
jk it's all in server.py. Here is the default settings (inclusive):

## Version 2-4:
```conf
WORKSPACE = Path(os.path.expanduser("~/AI_Workspace"))
ROOT_DIR = WORKSPACE / "root"
DOCKER_DIR = WORKSPACE / ".docker"
CHAT_FILE = WORKSPACE / ".active_chat.json"

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
SEARX_URL = os.environ.get("SEARX_URL", "http://localhost:8080")
TALK_CMD = os.environ.get("AI_TALK_CMD", "say")
MAX_CONTEXT_TOKENS = 32768
PORT = 8001

DOCKER_IMAGE = "ai-workspace-sandbox:latest"
DOCKER_CONTAINER = "ai-workspace-shell"
```
## Version 5 & 6:
```conf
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
```
## Version 7+:
```conf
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
```
DOCKER_CONTAINER = os.environ.get("SANDBOX_CONTAINER", "ai-workspace-shell")
IN_DOCKER = os.path.exists("/.dockerenv")
``

# ☸️ k8s-mcp-server

> A single-file MCP server that gives **Claude Desktop** live read access to your Kubernetes cluster — list failing pods, stream logs, check deployments, and browse events, all in natural language.

Built with the official [`mcp`](https://pypi.org/project/mcp/) Python SDK (Anthropic) and the [`kubernetes`](https://pypi.org/project/kubernetes/) Python client.

---

## ✨ What you can ask Claude

Once connected, just talk to Claude naturally:

- *"Are there any crashing pods in the default namespace?"*
- *"Show me the last 50 lines of logs for pod api-server-xyz."*
- *"What's the rollout status of the frontend deployment?"*
- *"Give me all Warning events across the whole cluster."*
- *"My pod keeps OOMKilling — check the previous container logs and cluster events."*

---

## 🛠 Tools exposed

| Tool | Equivalent kubectl command | Description |
|---|---|---|
| `list_failed_pods` | `kubectl get pods --field-selector=status.phase!=Running` | Finds pods in CrashLoopBackOff, Pending, Error, OOMKilled, etc. |
| `get_pod_logs` | `kubectl logs <pod> --tail=N` | Streams recent log lines; supports `previous=true` for crashed containers |
| `get_deployment_status` | `kubectl rollout status deployment/<name>` | Desired / ready / available / updated replica counts + conditions |
| `get_cluster_events` | `kubectl get events --sort-by=lastTimestamp` | Recent cluster events, filterable by Warning / Normal |

---

## 📋 Prerequisites

- Python **3.11+**
- [`uv`](https://github.com/astral-sh/uv) or `pip`
- A running cluster — [minikube](https://minikube.sigs.k8s.io/) works great locally
- `kubectl` configured and working (`kubectl get pods` should succeed)
- [Claude Desktop](https://claude.ai/download) installed

---

## 🚀 Step-by-step setup

Follow these steps exactly from where you are — the `k8s-mcp` folder is already created on your machine and you have `k8s_mcp_server.py` inside it.

### Step 1 — Push the repo to GitHub

You already created the repo on GitHub. Now link your local folder to it and push:

```bash
cd k8s-mcp

# Initialize git (if you haven't yet)
git init

# Add all files
git add .

# First commit
git commit -m "feat: initial k8s MCP server"

# Point to your GitHub repo (replace YOUR_USERNAME with your GitHub handle)
git remote add origin https://github.com/YOUR_USERNAME/k8s-mcp-server.git

# Push to main branch
git push -u origin main
```

> If your default branch is `master` instead of `main`, use `git push -u origin master`.

---

### Step 2 — Create a virtual environment

Still inside `k8s-mcp/`, run:

```bash
# Option A — with uv (recommended)
pip install uv
uv venv .venv

# Option B — with plain Python
python3 -m venv .venv
```

Activate it:

```bash
# macOS / Linux
source .venv/bin/activate

# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
```

You should see `(.venv)` at the start of your terminal prompt.

---

### Step 3 — Install dependencies

```bash
# Option A — with uv
uv pip install "mcp[cli]" kubernetes

# Option B — with pip
pip install "mcp[cli]" kubernetes
```

Verify the install:

```bash
python -c "import mcp, kubernetes; print('✅ dependencies OK')"
```

---

### Step 4 — Start your minikube cluster

```bash
minikube start
```

Check it is working:

```bash
kubectl get nodes
# NAME       STATUS   ROLES           AGE   VERSION
# minikube   Ready    control-plane   ...   v1.xx.x
```

---

### Step 5 — Test the server with MCP Inspector

Before wiring to Claude Desktop, verify every tool works in the browser UI:

```bash
mcp dev k8s_mcp_server.py
```

This opens the **MCP Inspector** at **http://localhost:5173**.

In the Inspector:
1. Click **Connect**
2. Go to the **Tools** tab
3. Try `list_failed_pods` with `namespace = default`
4. Try `get_cluster_events` with `namespace = default`

If you get JSON back, the server is working correctly. Press `Ctrl+C` to stop.

---

### Step 6 — Find the absolute path to your Python interpreter

Claude Desktop needs the **full absolute path** — it does not inherit your shell's PATH.

```bash
# Make sure your venv is activated, then:

# macOS / Linux
which python
# Example output: /Users/alice/k8s-mcp/.venv/bin/python

# Windows (PowerShell)
(Get-Command python).Source
# Example output: C:\Users\alice\k8s-mcp\.venv\Scripts\python.exe
```

Copy this path — you'll need it in the next step.

---

### Step 7 — Connect to Claude Desktop

Open the Claude Desktop config file:

| Platform | File location |
|----------|--------------|
| macOS    | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Windows  | `%APPDATA%\Claude\claude_desktop_config.json` |

If the file does not exist yet, create it. Add the following, replacing the placeholder paths with your real ones:

```json
{
  "mcpServers": {
    "kubernetes": {
      "command": "/Users/alice/k8s-mcp/.venv/bin/python",
      "args": ["/Users/alice/k8s-mcp/k8s_mcp_server.py"]
    }
  }
}
```

**Windows example:**

```json
{
  "mcpServers": {
    "kubernetes": {
      "command": "C:\\Users\\alice\\k8s-mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\Users\\alice\\k8s-mcp\\k8s_mcp_server.py"]
    }
  }
}
```

---

### Step 8 — Restart Claude Desktop

Fully quit Claude Desktop (do not just close the window — use **Quit** from the menu or system tray), then reopen it.

Confirm it is working:
- Look for the 🔨 hammer icon in the chat input bar
- Click it — you should see `kubernetes` listed with 4 tools

---

### Step 9 — Commit the README and push

```bash
cd k8s-mcp
git add README.md
git commit -m "docs: add README with setup instructions"
git push
```

---

## 📁 Project structure

```
k8s-mcp/
├── k8s_mcp_server.py   # The entire MCP server — one file
├── README.md           # This file
└── .venv/              # Virtual environment (not committed)
```

---

## 🏗 How it works

```
You (natural language)
        │
        ▼
  Claude Desktop
        │  JSON-RPC over stdio (spawns the Python process)
        ▼
k8s_mcp_server.py  ──  mcp.server.fastmcp (FastMCP)
        │
        │  kubernetes Python client
        ▼
  ~/.kube/config  →  Kubernetes API Server  →  minikube / cluster
```

1. Claude Desktop reads `claude_desktop_config.json` at startup and spawns the Python process.
2. The `mcp` SDK handles the JSON-RPC protocol; Claude auto-discovers the 4 tools.
3. When you ask about your cluster, Claude picks the right tool(s), calls them with arguments, and summarises the results.
4. The server uses your local `~/.kube/config` — same credentials as `kubectl`.

---

## 🔒 Permissions (remote clusters)

For minikube, no extra setup is needed. For remote clusters, your kubeconfig user needs at minimum:

```yaml
rules:
  - apiGroups: [""]
    resources: ["pods", "pods/log", "events"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["apps"]
    resources: ["deployments"]
    verbs: ["get", "list", "watch"]
```

---

## 🐛 Troubleshooting

**Server doesn't appear in Claude Desktop**
- Validate your JSON config (no trailing commas, use `"` not `'`)
- Make sure you used absolute paths everywhere
- Check Claude Desktop logs: `~/Library/Logs/Claude/mcp-server-kubernetes.log` (macOS)

**`ConfigException: Invalid kube-config file`**
- Add `"KUBECONFIG": "/Users/you/.kube/config"` to an `"env"` block in the config JSON

**`ApiException: Forbidden`**
- Your cluster user lacks RBAC permissions — see the Permissions section above

**`ModuleNotFoundError: No module named 'mcp'`**
- The `command` path is not pointing to the venv Python — re-run `which python` with the venv active

---

## 📄 License

MIT — do whatever you want with it.

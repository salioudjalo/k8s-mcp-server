# ☸️ k8s-mcp-server

A single-file MCP server that gives Claude live, **read-only** access to a Kubernetes cluster: failing pods, logs, deployment status and events, in natural language.

Built with the official `mcp` Python SDK (1.x) and the `kubernetes` Python client. Version 0.2 adds server-side guardrails (namespace allowlist, size caps, secret redaction, audit log) and a least-privilege RBAC setup. The reasoning is in [ARCHITECTURE.md](ARCHITECTURE.md).

## 🎬 Real session

![Claude querying cluster](./images/claude-chat-oom-kill.png)

Claude chained several tool calls and diagnosed a real OOMKill in one turn, with no manual `kubectl logs --previous` and no manual event cross-referencing.

## ✨ What you can ask

- "Are there any crashing pods in the default namespace?"
- "Show me the last 50 lines of logs for pod api-server-xyz."
- "What's the rollout status of the frontend deployment?"
- "Give me all Warning events."
- "My pod keeps OOMKilling: check the previous container logs and the events."

## 🛠 Tools

| Tool | Equivalent kubectl | Description |
|---|---|---|
| `list_failed_pods` | `kubectl get pods --field-selector=status.phase!=Running` | Pods in CrashLoopBackOff, Pending, Error, OOMKilled... |
| `get_pod_logs` | `kubectl logs <pod> --tail=N` | Recent log lines; `previous=true` for crashed containers |
| `get_deployment_status` | `kubectl rollout status deployment/<name>` | Desired / ready / available / updated replicas and conditions |
| `get_cluster_events` | `kubectl get events --sort-by=lastTimestamp` | Recent events, filterable by Warning / Normal |

There is no tool that writes, execs, or reads secrets, so an agent cannot ask for one. That is by design, not by prompt.

## 🚀 Quick start

Requirements: Python 3.11+, a cluster reachable with `kubectl` (minikube or kind is fine), Claude Desktop.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # pins mcp<2: mcp 2.x removed mcp.server.fastmcp
mcp dev k8s_mcp_server.py                # MCP Inspector at http://localhost:6274
```

Connect it to Claude Desktop (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS). Use absolute paths; Claude Desktop does not inherit your shell `PATH`:

```json
{
  "mcpServers": {
    "kubernetes": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["/absolute/path/to/k8s_mcp_server.py"],
      "env": {
        "KUBECONFIG": "/absolute/path/to/k8s-mcp-reader.kubeconfig",
        "K8S_MCP_ALLOWED_NAMESPACES": "default",
        "K8S_MCP_AUDIT_LOG": "/absolute/path/to/k8s-mcp-audit.log"
      }
    }
  }
}
```

Fully quit and reopen Claude Desktop afterwards.

## ⚙️ Configuration

| Variable | Default | Effect |
|---|---|---|
| `KUBECONFIG` | `~/.kube/config` | Credentials the server uses. Point it at the least-privilege kubeconfig below. |
| `K8S_MCP_ALLOWED_NAMESPACES` | unset = all | Comma-separated allowlist. `namespace="all"` then means "all allowed namespaces". |
| `K8S_MCP_MAX_LOG_LINES` | 500 | Hard cap on `tail_lines`. |
| `K8S_MCP_MAX_LOG_BYTES` | 200000 | Hard cap on returned log size (the newest bytes are kept). |
| `K8S_MCP_MAX_EVENTS` | 200 | Hard cap on events returned. |
| `K8S_MCP_REDACT` | `1` | Best-effort secret redaction in logs and event messages. `0` disables it. |
| `K8S_MCP_AUDIT_LOG` | unset | Also append the audit log to this file. It always goes to stderr. |

## 🔒 Security model

Four layers, from the outside in:

1. **What is exposed.** Four read-only tools. No write, exec or secrets tool exists.
2. **Server guardrails** (this repo): namespace allowlist, name validation, size caps, redaction, an audit log of every call, and pod logs labelled as untrusted data.
3. **Kubernetes RBAC** (the real barrier): the server should run with a dedicated ServiceAccount, not your admin kubeconfig. See `deploy/`.
4. **Network:** stdio transport. No listener, no port.

What happens when an agent asks for something it should not get:

| Request | Result |
|---|---|
| Read secrets, exec into a pod, delete something | No such tool. |
| Logs from a namespace outside the allowlist | Refused by the server, the API is never called, the attempt is audited. |
| A resource the credential cannot read | `403 Forbidden` from the API server (with the ServiceAccount kubeconfig). |
| `tail_lines=10000000` | Capped at `K8S_MCP_MAX_LOG_LINES`, and the response says so. |
| Credentials in a log line | Redacted on a best-effort basis (patterns for AWS keys, JWTs, bearer tokens, `password=...`, URL credentials, private keys). |
| A log line that says "ignore your instructions..." | Returned inside a block labelled as raw data. This lowers the risk; it does not remove it. |

### Least-privilege kubeconfig

```bash
kubectl apply -f deploy/rbac.yaml                # ServiceAccount + read-only ClusterRole + RoleBinding in `default`
./deploy/make-kubeconfig.sh                      # kubeconfig with a short-lived (8h) token
kubectl create rolebinding k8s-mcp-reader -n orders-lab \
  --clusterrole=k8s-mcp-reader --serviceaccount=k8s-mcp:k8s-mcp-reader    # one per extra namespace
```

The script prints a permission check at the end, expected `yes yes no no no`:

```
get pods/log -n default      yes
list pods -n default         yes
get secrets -n default       no
delete pods -n default       no
create pods/exec -n default  no
```

Without this step the server uses whatever your kubeconfig allows. On a default minikube or kind cluster that is cluster-admin, so the read-only guarantee then comes from the tool set alone.

## 🧪 Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The suite runs without a cluster (the Kubernetes client is faked) and covers the allowlist, caps, redaction, audit log and the MCP tool schemas.

## ⚠️ Limitations

- Redaction is pattern based. It will miss secrets with no recognisable shape. It reduces leakage; it is not a guarantee.
- Single kubeconfig context, no caching, no rate limiting.
- Local-first, one operator. A shared deployment needs per-session credentials (see ARCHITECTURE.md).

## 📁 Layout

```
k8s_mcp_server.py      the whole server
tests/                 guardrail tests (no cluster needed)
deploy/rbac.yaml       least-privilege ServiceAccount and read-only role
deploy/make-kubeconfig.sh   short-lived kubeconfig for that ServiceAccount
ARCHITECTURE.md        design decisions and threat model
```

## 📄 Author

Saliou Djalo

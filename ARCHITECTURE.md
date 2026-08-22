# Architecture

## Why these four tools, and not a generic `kubectl` passthrough

An early design decision was to expose four purpose-built, read-only tools
(`list_failed_pods`, `get_pod_logs`, `get_deployment_status`, `get_cluster_events`)
instead of one generic "run any kubectl command" tool.

A generic passthrough is faster to build, but it pushes all the judgement onto
the model at request time: what flags are safe, what output format to parse,
what a "failed" pod even means. Purpose-built tools bake that judgement into
the server once, so every call is predictable, auditable, and impossible to
misuse for a write operation by construction — not by prompt instruction. This
mirrors how you'd design an internal platform API for human engineers: narrow,
intention-revealing endpoints beat a raw shell.

## The read-only boundary

The server never calls a Kubernetes API verb outside `get`, `list`, or `watch`.
This is enforced at two levels:

1. **Code level** — the `kubernetes` Python client is only ever invoked with
   read methods (`list_namespaced_pod`, `read_namespaced_pod_log`, etc.). There
   is no code path that can construct a `create`, `patch`, `delete`, or `exec`
   call.
2. **RBAC level** — the recommended ClusterRole (see README `Permissions`
   section) only grants `get/list/watch` on `pods`, `pods/log`, `events`, and
   `deployments`. Even if the code had a bug, the service account it runs as
   physically cannot mutate the cluster.

This matters specifically because the caller is a model, not a human typing a
command. An agent can be prompted, confused, or manipulated into requesting an
action it shouldn't take — the guarantee needs to live in what the tool is
*capable* of doing, not in what it's *instructed* to do.

## Authentication and scope

The server reuses the local `~/.kube/config` — the same credentials and
context `kubectl` already uses. There's no separate credential store, no
token minted for the AI agent, and no elevated service account. Whatever
namespaces and resources the human operator can see with `kubectl get pods`,
and no more, is what the agent can see.

This was a deliberate simplification for a single-operator, local-first tool.
It is *not* the right model for a shared, multi-user, or production-facing
deployment — see Limitations below.

## Data flow

```
You (natural language)
        │
        ▼
  Claude Desktop
        │  JSON-RPC over stdio (spawns the Python process)
        ▼
k8s_mcp_server.py ── mcp.server.fastmcp (FastMCP)
        │
        │  kubernetes Python client
        ▼
  ~/.kube/config → Kubernetes API Server → minikube / cluster
```

Claude Desktop spawns the server as a subprocess and speaks JSON-RPC to it
over stdio — there is no network listener, no exposed port, and no
long-running service to secure. The blast radius of the process is whatever
the local kubeconfig can already do.

## Why a single file

`k8s_mcp_server.py` is intentionally one file. For a four-tool, read-only
server, splitting into a package (`tools/`, `client.py`, `server.py`) adds
navigation overhead without adding safety or testability. The moment this
grows past ~8-10 tools, or gains any state beyond "call the K8s API and
return JSON," that trade-off flips and it should be split — see Limitations.

## What I'd change for multi-cluster / production use

This was built as a focused, honest proof of concept, not a production
platform tool. Scaling it up would mean:

- **Per-cluster, scoped credentials** instead of the operator's own
  kubeconfig — likely a short-lived token per cluster, requested per session,
  not a standing credential the agent process holds.
- **An explicit audit log** of every tool call and its arguments, separate
  from Claude Desktop's own logs — for a shared or production tool, "what did
  the agent actually query" needs to be answerable independently of the model
  provider's logging.
- **Result size and truncation limits** — `get_pod_logs` currently trusts the
  caller-supplied `tail` value; at scale this needs hard caps to avoid an
  agent accidentally pulling gigabytes of logs into context.
- **Splitting tool definitions from the Kubernetes client code** once the
  tool count grows, so each tool can be tested independently of a live
  cluster (currently, verifying a tool means running it against minikube).

## Limitations (current version)

- Single kubeconfig context at a time — no multi-cluster routing.
- No caching: every call hits the live API server directly.
- No rate limiting on tool calls from the agent side.
- Local-first: designed for one operator's desktop, not a shared or
  multi-tenant deployment.
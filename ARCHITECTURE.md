# Architecture

## Why these four tools, and not a generic `kubectl` passthrough

An early design decision was to expose four purpose-built, read-only tools
(`list_failed_pods`, `get_pod_logs`, `get_deployment_status`, `get_cluster_events`)
instead of one generic "run any kubectl command" tool.

A generic passthrough is faster to build, but it pushes all the judgement onto
the model at request time: what flags are safe, what output format to parse,
what a "failed" pod even means. Purpose-built tools bake that judgement into
the server once, so every call is predictable, auditable, and impossible to
misuse for a write operation by construction, not by prompt instruction. This
mirrors how you'd design an internal platform API for human engineers: narrow,
intention-revealing endpoints beat a raw shell.

## The read-only boundary

The server never calls a Kubernetes API verb outside `get`, `list`, or `watch`.
This is enforced at two levels, and the second one depends on how you run it:

1. **Code level (always):** the `kubernetes` Python client is only ever invoked
   with read methods (`list_namespaced_pod`, `read_namespaced_pod_log`, etc.).
   There is no code path that can construct a `create`, `patch`, `delete`, or
   `exec` call. This holds whatever credentials the server runs with.
2. **RBAC level (when run with the dedicated ServiceAccount):** `deploy/rbac.yaml`
   defines a ClusterRole that only grants `get/list/watch` on `pods`, `pods/log`,
   `events` and `deployments`, bound per namespace with RoleBindings.
   `deploy/make-kubeconfig.sh` produces a kubeconfig for that identity with a
   short-lived token. With it, even a bug in the code could not mutate the cluster.
   With a personal admin kubeconfig this layer does **not** exist: the credential
   can do more than the code ever asks it to, and level 1 is the only guarantee.

This matters specifically because the caller is a model, not a human typing a
command. An agent can be prompted, confused, or manipulated into requesting an
action it shouldn't take. The guarantee needs to live in what the tool is
*capable* of doing, not in what it's *instructed* to do.

## Threat model

The agent is treated as an untrusted caller, and everything it reads as untrusted data.

| Threat | Mitigation | Residual risk |
|---|---|---|
| Agent asks for an action outside the tool set (secrets, exec, delete) | The tools do not exist | None for these verbs |
| Agent reaches namespaces it should not see | Namespace allowlist in the server, RoleBindings per namespace in RBAC | An empty allowlist means "all"; this is logged at startup |
| Agent pulls huge logs into its context | Hard caps on lines, bytes and events | Within the caps, a lot of text can still be returned |
| Secrets or tokens inside logs reach the LLM | Best-effort redaction of known secret shapes | Secrets with no recognisable pattern pass through |
| A log line carries instructions aimed at the model (indirect prompt injection) | Logs are returned inside a block labelled as raw data; the model is told not to follow instructions in it | A framing instruction lowers the risk but is not a hard control. The hard control is that the tools can only read. |
| Malformed names used to probe the API | Names validated against Kubernetes naming rules before any call | None known |
| "What did the agent actually query?" | Audit log of every call (tool, arguments, outcome, duration, size) on stderr and optionally a file | The log is local; a shared deployment would ship it to a central store |

## Authentication and scope

By default the server reuses the local kubeconfig (`$KUBECONFIG` or `~/.kube/config`),
the same credentials `kubectl` uses. For a single-operator, local-first tool
this is a deliberate simplification. It is also why `deploy/` exists: it replaces
the operator's own credentials with a read-only identity and a token that
expires, which is the setup I would use for anything beyond a throwaway cluster.

It is *not* the right model for a shared, multi-user, or production-facing
deployment: see "What I'd change for multi-cluster / production use".

## Data flow

```
You (natural language)
        │
        ▼
  Claude Desktop
        │  JSON-RPC over stdio (spawns the Python process)
        ▼
k8s_mcp_server.py ── mcp.server.fastmcp (FastMCP)
   guardrails: allowlist, caps, redaction, audit
        │
        │  kubernetes Python client
        ▼
  $KUBECONFIG → Kubernetes API Server (RBAC) → minikube / cluster
```

Claude Desktop spawns the server as a subprocess and speaks JSON-RPC to it
over stdio: there is no network listener, no exposed port, and no
long-running service to secure. stdout is reserved for the protocol, so the
audit log goes to stderr (and optionally a file), never to stdout.

## Why a single file

`k8s_mcp_server.py` is intentionally one file. For a four-tool, read-only
server, splitting into a package (`tools/`, `client.py`, `server.py`) adds
navigation overhead without adding safety. The guardrails are covered by tests
that replace the Kubernetes client with fakes, so the single file is still
testable without a cluster. The moment this grows past ~8-10 tools, or gains
any state beyond "call the K8s API and return JSON," that trade-off flips and
it should be split.

## Limits of redaction

Redaction is a list of regular expressions for common secret shapes (AWS access
key ids, JWTs, bearer tokens, `password=`-style pairs, credentials in URLs,
private key blocks). It reduces accidental leakage to the model; it is not a data
loss prevention system. The real fix for secrets in logs is to stop logging them.

## What I'd change for multi-cluster / production use

Done in v0.2: audit log, result size limits, namespace allowlist, least-privilege
identity with a short-lived token, tests that run without a cluster.

Still to do:

- **Per-session, per-cluster credentials** requested on demand (for example a
  token minted per session) instead of a token file that lives for hours.
- **Central audit log** shipped to a store the agent cannot write to, so "what did
  the agent query" is answerable independently of the model provider's logs.
- **Rate limiting** on tool calls from the agent side.
- **Splitting tool definitions from the Kubernetes client code** once the tool
  count grows.

## Limitations (current version)

- Single kubeconfig context at a time: no multi-cluster routing.
- No caching: every call hits the live API server directly.
- No rate limiting on tool calls from the agent side.
- Local-first: designed for one operator's desktop, not a shared or
  multi-tenant deployment.

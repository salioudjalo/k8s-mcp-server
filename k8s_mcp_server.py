"""
Kubernetes MCP Server
Exposes Kubernetes cluster information as tools for Claude via the MCP protocol.
Uses the official `mcp` package (mcp.server.fastmcp) and the kubernetes Python client.
"""

import json
from mcp.server.fastmcp import FastMCP
from kubernetes import client, config
from kubernetes.client.rest import ApiException

# ---------------------------------------------------------------------------
# Server bootstrap
# ---------------------------------------------------------------------------

mcp = FastMCP(
    "Kubernetes Cluster Inspector",
    dependencies=["kubernetes"],
)

# ---------------------------------------------------------------------------
# Kubernetes client helpers
# ---------------------------------------------------------------------------

def _load_k8s_config() -> None:
    """
    Try in-cluster config first (running inside a Pod), fall back to
    the local kubeconfig (minikube / kubectl context on your laptop).
    """
    try:
        config.load_incluster_config()
    except config.ConfigException:
        config.load_kube_config()  # reads ~/.kube/config by default


def _core_v1() -> client.CoreV1Api:
    _load_k8s_config()
    return client.CoreV1Api()


def _apps_v1() -> client.AppsV1Api:
    _load_k8s_config()
    return client.AppsV1Api()


# ---------------------------------------------------------------------------
# Tool 1 – List failed / unhealthy pods
# ---------------------------------------------------------------------------

@mcp.tool()
def list_failed_pods(namespace: str = "default") -> str:
    """
    List all pods in a Kubernetes namespace that are NOT in a Running or
    Succeeded state (e.g. CrashLoopBackOff, Pending, OOMKilled, Error).

    Use this tool when the user asks about unhealthy pods, failing workloads,
    pods that are crashing, or wants a health-check of a namespace.

    Args:
        namespace: Kubernetes namespace to inspect. Use "all" to scan every
                   namespace. Defaults to "default".

    Returns:
        A JSON-formatted list of failing pods with name, namespace, phase,
        and per-container status / restart counts.
    """
    v1 = _core_v1()

    try:
        if namespace == "all":
            pods = v1.list_pod_for_all_namespaces(watch=False).items
        else:
            pods = v1.list_namespaced_pod(namespace=namespace, watch=False).items
    except ApiException as exc:
        return json.dumps({"error": f"Kubernetes API error: {exc.reason} (HTTP {exc.status})"})

    healthy_phases = {"Running", "Succeeded"}
    failing = []

    for pod in pods:
        phase = pod.status.phase or "Unknown"
        if phase in healthy_phases:
            # Still check container statuses for CrashLoopBackOff inside Running pods
            waiting_reasons = []
            if pod.status.container_statuses:
                for cs in pod.status.container_statuses:
                    if cs.state and cs.state.waiting and cs.state.waiting.reason:
                        waiting_reasons.append(
                            f"{cs.name}: {cs.state.waiting.reason}"
                        )
            if not waiting_reasons:
                continue  # genuinely healthy

        container_info = []
        if pod.status.container_statuses:
            for cs in pod.status.container_statuses:
                state_desc = "unknown"
                if cs.state:
                    if cs.state.running:
                        state_desc = "running"
                    elif cs.state.waiting and cs.state.waiting.reason:
                        state_desc = cs.state.waiting.reason
                    elif cs.state.terminated and cs.state.terminated.reason:
                        state_desc = cs.state.terminated.reason
                container_info.append({
                    "container": cs.name,
                    "ready": cs.ready,
                    "restarts": cs.restart_count,
                    "state": state_desc,
                })

        failing.append({
            "name": pod.metadata.name,
            "namespace": pod.metadata.namespace,
            "phase": phase,
            "containers": container_info,
        })

    if not failing:
        return json.dumps({"message": f"All pods in '{namespace}' are healthy.", "failing_pods": []})

    return json.dumps({"failing_pods": failing}, indent=2)


# ---------------------------------------------------------------------------
# Tool 2 – Get pod logs
# ---------------------------------------------------------------------------

@mcp.tool()
def get_pod_logs(
    pod_name: str,
    namespace: str = "default",
    container: str | None = None,
    tail_lines: int = 100,
    previous: bool = False,
) -> str:
    """
    Fetch recent log output from a specific pod (and optionally a specific
    container within that pod).

    Use this tool when the user wants to debug a pod, read error messages,
    see application output, or investigate why a pod crashed. Works for both
    currently-running pods and terminated/previous container instances.

    Args:
        pod_name:   Name of the pod to fetch logs from.
        namespace:  Kubernetes namespace the pod lives in. Defaults to "default".
        container:  Name of the container inside the pod. Required only for
                    multi-container pods; omit for single-container pods.
        tail_lines: How many lines to return from the end of the log (default 100).
        previous:   If True, return logs from the *previous* (crashed) container
                    instance. Useful for diagnosing CrashLoopBackOff.

    Returns:
        A plain-text string containing the log output, or an error message.
    """
    v1 = _core_v1()

    kwargs: dict = {
        "name": pod_name,
        "namespace": namespace,
        "tail_lines": tail_lines,
        "previous": previous,
    }
    if container:
        kwargs["container"] = container

    try:
        logs = v1.read_namespaced_pod_log(**kwargs)
        if not logs.strip():
            return "(Pod log is empty)"
        return logs
    except ApiException as exc:
        return f"Error fetching logs: {exc.reason} (HTTP {exc.status})\n{exc.body}"


# ---------------------------------------------------------------------------
# Tool 3 – Get deployment status
# ---------------------------------------------------------------------------

@mcp.tool()
def get_deployment_status(namespace: str = "default", deployment_name: str | None = None) -> str:
    """
    Return the rollout status and replica counts for one or all Deployments in
    a namespace — i.e. desired vs ready vs available vs updated replicas.

    Use this tool when the user asks about deployments, rollout progress,
    whether a deployment is healthy, or how many replicas are running.

    Args:
        namespace:       Kubernetes namespace to inspect. Defaults to "default".
        deployment_name: Name of a specific deployment. Omit to list every
                         deployment in the namespace.

    Returns:
        JSON describing each deployment's replica counts and rollout conditions.
    """
    v1apps = _apps_v1()

    try:
        if deployment_name:
            deployments = [v1apps.read_namespaced_deployment(
                name=deployment_name, namespace=namespace
            )]
        else:
            deployments = v1apps.list_namespaced_deployment(namespace=namespace).items
    except ApiException as exc:
        return json.dumps({"error": f"Kubernetes API error: {exc.reason} (HTTP {exc.status})"})

    results = []
    for dep in deployments:
        spec_replicas = dep.spec.replicas or 0
        status = dep.status or client.V1DeploymentStatus()

        conditions = []
        if status.conditions:
            for cond in status.conditions:
                conditions.append({
                    "type": cond.type,
                    "status": cond.status,
                    "reason": cond.reason,
                    "message": cond.message,
                })

        results.append({
            "name": dep.metadata.name,
            "namespace": dep.metadata.namespace,
            "replicas": {
                "desired": spec_replicas,
                "ready": status.ready_replicas or 0,
                "available": status.available_replicas or 0,
                "updated": status.updated_replicas or 0,
                "unavailable": status.unavailable_replicas or 0,
            },
            "conditions": conditions,
        })

    if not results:
        return json.dumps({"message": f"No deployments found in namespace '{namespace}'."})

    return json.dumps({"deployments": results}, indent=2)


# ---------------------------------------------------------------------------
# Tool 4 – Get cluster events
# ---------------------------------------------------------------------------

@mcp.tool()
def get_cluster_events(
    namespace: str = "default",
    event_type: str | None = None,
    limit: int = 50,
) -> str:
    """
    Retrieve recent Kubernetes Events for a namespace. Events record things
    like pod scheduling, image pull failures, OOMKill notices, node pressure,
    and other cluster activity.

    Use this tool when the user wants to know what has been happening in the
    cluster recently, why a pod failed to start, or to get a high-level
    summary of cluster activity. This is equivalent to `kubectl get events`.

    Args:
        namespace:   Namespace to query. Use "all" to fetch cluster-wide events.
                     Defaults to "default".
        event_type:  Filter by event type. Pass "Warning" to see only warnings,
                     "Normal" to see only informational events, or omit to see all.
        limit:       Maximum number of events to return (default 50).

    Returns:
        JSON list of events sorted by most recent first, including the involved
        object, reason, message, and count.
    """
    v1 = _core_v1()

    try:
        if namespace == "all":
            events = v1.list_event_for_all_namespaces(watch=False, limit=limit * 2).items
        else:
            events = v1.list_namespaced_event(
                namespace=namespace, watch=False, limit=limit * 2
            ).items
    except ApiException as exc:
        return json.dumps({"error": f"Kubernetes API error: {exc.reason} (HTTP {exc.status})"})

    if event_type:
        events = [e for e in events if (e.type or "").lower() == event_type.lower()]

    # Sort newest-first using last_timestamp, falling back to event_time
    def _ts(e):
        ts = e.last_timestamp or e.event_time
        return ts.timestamp() if ts else 0

    events = sorted(events, key=_ts, reverse=True)[:limit]

    result = []
    for ev in events:
        result.append({
            "namespace": ev.metadata.namespace,
            "type": ev.type,
            "reason": ev.reason,
            "message": ev.message,
            "count": ev.count or 1,
            "object": f"{ev.involved_object.kind}/{ev.involved_object.name}",
            "last_seen": str(ev.last_timestamp or ev.event_time or "unknown"),
        })

    if not result:
        msg = f"No events found in namespace '{namespace}'"
        if event_type:
            msg += f" with type '{event_type}'"
        return json.dumps({"message": msg, "events": []})

    return json.dumps({"events": result}, indent=2)


# ---------------------------------------------------------------------------
# Entry point — stdio transport for Claude Desktop
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # stdio is the correct transport for Claude Desktop integration.
    # Claude Desktop spawns this process and communicates over stdin/stdout.
    mcp.run(transport="stdio")

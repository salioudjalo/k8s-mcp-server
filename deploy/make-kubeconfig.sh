#!/usr/bin/env bash
# Build a kubeconfig that authenticates as the least-privilege ServiceAccount
# (deploy/rbac.yaml) with a SHORT-LIVED token, so the MCP server never holds
# your admin credentials.
#
#   kubectl apply -f deploy/rbac.yaml
#   ./deploy/make-kubeconfig.sh                 # writes ./k8s-mcp-reader.kubeconfig
#   KUBECONFIG=$PWD/k8s-mcp-reader.kubeconfig python k8s_mcp_server.py
#
# Needs kubectl >= 1.24 (kubectl create token). Re-run when the token expires.
set -euo pipefail

SA_NS="${SA_NS:-k8s-mcp}"
SA_NAME="${SA_NAME:-k8s-mcp-reader}"
DURATION="${DURATION:-8h}"
OUT="${1:-./k8s-mcp-reader.kubeconfig}"

CLUSTER="$(kubectl config view --minify -o jsonpath='{.contexts[0].context.cluster}')"
SERVER="$(kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}')"
CA_DATA="$(kubectl config view --minify --raw -o jsonpath='{.clusters[0].cluster.certificate-authority-data}')"
if [ -z "$CA_DATA" ]; then
  # minikube stores a path to the CA file instead of embedding it
  CA_FILE="$(kubectl config view --minify --raw -o jsonpath='{.clusters[0].cluster.certificate-authority}')"
  CA_DATA="$(base64 < "$CA_FILE" | tr -d '\n')"
fi

TOKEN="$(kubectl create token "$SA_NAME" -n "$SA_NS" --duration="$DURATION")"

umask 077   # the file holds a bearer token: owner read/write only
cat > "$OUT" <<EOF
apiVersion: v1
kind: Config
clusters:
  - name: "$CLUSTER"
    cluster:
      server: "$SERVER"
      certificate-authority-data: "$CA_DATA"
users:
  - name: "$SA_NAME"
    user:
      token: "$TOKEN"
contexts:
  - name: "$SA_NAME@$CLUSTER"
    context:
      cluster: "$CLUSTER"
      user: "$SA_NAME"
current-context: "$SA_NAME@$CLUSTER"
EOF

echo "Wrote $OUT (token valid for $DURATION). Never commit this file."
echo
echo "Verify the permissions (expected: yes / yes / no / no / no):"
for check in "get pods/log -n default" "list pods -n default" "get secrets -n default" "delete pods -n default" "create pods/exec -n default"; do
  printf '  %-34s ' "$check"
  KUBECONFIG="$OUT" kubectl auth can-i $check || true
done

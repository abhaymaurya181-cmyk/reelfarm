"""What this worker runs on, for pricing: node pool, machine type, region,
and the CPU/memory this pod reserved.

Pod requests come from the downward API (env vars). Node labels do not: the
downward API cannot read them, so we ask the Kubernetes API once at start-up
for our own node (RBAC: get nodes, read-only). The labels are the ones GKE
sets itself, so the same code works on kind (labels copied in cluster.yaml)
and on GKE.

If the lookup fails, the fields are left out and the API prices the frame as
on-demand in the default region, so cost is never under-reported.
"""

import json
import os
import ssl
import urllib.request

from .log import event

SA = "/var/run/secrets/kubernetes.io/serviceaccount"


def _node_labels(name: str) -> dict:
    host = os.environ["KUBERNETES_SERVICE_HOST"]
    port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
    with open(f"{SA}/token") as f:
        token = f.read().strip()
    ctx = ssl.create_default_context(cafile=f"{SA}/ca.crt")
    req = urllib.request.Request(f"https://{host}:{port}/api/v1/nodes/{name}",
                                 headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, context=ctx, timeout=5) as r:
        return json.load(r)["metadata"].get("labels", {})


def lookup() -> dict:
    info: dict = {}
    if cpu := os.environ.get("CPU_REQUEST_MILLI"):
        info["cpu_request"] = int(cpu) / 1000
    if mem := os.environ.get("MEMORY_REQUEST_MI"):
        info["memory_request_gb"] = round(int(mem) / 1024, 3)
    node = os.environ.get("NODE_NAME")
    if not node:
        return info
    try:
        labels = _node_labels(node)
    except Exception as e:  # no RBAC, API server busy...: price conservatively
        event("node_lookup_failed", node=node, error=str(e)[:200])
        return info
    info["pool"] = "spot" if labels.get("cloud.google.com/gke-spot") == "true" else "on-demand"
    if t := labels.get("node.kubernetes.io/instance-type"):
        info["instance_type"] = t
    if r := labels.get("topology.kubernetes.io/region"):
        info["region"] = r
    event("node_info", node=node, **info)
    return info

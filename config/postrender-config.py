#!/usr/bin/env python3
import os
import re
import sys

import yaml


NAMESPACE = "showroom-gpu-config"
SERVICE = "gpu-config-plugin"
FAKE_NAMESPACE = "gpu-operator"
ROLE = "showroom-gpu-config"
RBAC_API = "rbac.authorization.k8s.io/v1"


def rbac(kind, name, **fields):
    return {"apiVersion": RBAC_API, "kind": kind, "metadata": {"name": name}, **fields}


def access(groups, resources, verbs, names=None):
    rule = {"apiGroups": groups, "resources": resources, "verbs": verbs}
    if names is not None:
        rule["resourceNames"] = names
    return rule


def rules_for_node(node):
    subject = {"kind": "ServiceAccount", "name": SERVICE, "namespace": NAMESPACE}
    cluster_role = rbac(
        "ClusterRole",
        ROLE,
        rules=[
            access(["authentication.k8s.io"], ["tokenreviews"], ["create"]),
            access(["authorization.k8s.io"], ["subjectaccessreviews"], ["create"]),
            access([""], ["nodes"], ["get"], [node]),
        ],
    )
    cluster_binding = rbac(
        "ClusterRoleBinding",
        ROLE,
        subjects=[subject],
        roleRef={"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": ROLE},
    )
    role = rbac(
        "Role",
        ROLE,
        rules=[
            access([""], ["configmaps"], ["get", "update"], ["topology", "gpu-config-selected"]),
            access([""], ["configmaps"], ["delete"], [f"topology-{node}"]),
            access(["apps"], ["deployments", "daemonsets"], ["list"]),
            access(["apps"], ["deployments"], ["patch"], ["status-updater", "topology-server"]),
            access(["apps"], ["daemonsets"], ["patch"], ["device-plugin", "nvidia-dcgm-exporter"]),
        ],
    )
    role["metadata"]["namespace"] = FAKE_NAMESPACE
    binding = rbac(
        "RoleBinding",
        ROLE,
        subjects=[subject],
        roleRef={"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": ROLE},
    )
    binding["metadata"]["namespace"] = FAKE_NAMESPACE
    selection = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"namespace": FAKE_NAMESPACE, "name": "gpu-config-selected"},
    }
    return [cluster_role, cluster_binding, role, binding, selection]


def main():
    node = os.environ.get("GPU_SHOWROOM_NODE", "")
    image_override = os.environ.get("GPU_SHOWROOM_CONFIG_IMAGE", "")
    pull_secret = os.environ.get("GPU_SHOWROOM_PULL_SECRET", "")
    if not node or not re.fullmatch(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?", node):
        sys.exit("GPU_SHOWROOM_NODE must name the enrolled CPU worker")
    allowed = {"ServiceAccount", "Service", "ConsolePlugin", "Deployment"}
    discard = {"Role", "RoleBinding", "ClusterRole", "ClusterRoleBinding"}
    output = []
    for doc in yaml.safe_load_all(sys.stdin):
        if not doc or doc["kind"] in discard:
            continue
        kind = doc["kind"]
        if kind not in allowed or doc["metadata"]["name"] != SERVICE:
            sys.exit(f"Unexpected object in GPU Config chart: {kind}/{doc['metadata']['name']}")
        if kind != "ConsolePlugin" and doc["metadata"].get("namespace") != NAMESPACE:
            sys.exit(f"GPU Config chart must be rendered in namespace {NAMESPACE}")
        if kind == "Deployment":
            spec = doc["spec"]
            spec["strategy"] = {"type": "Recreate"}
            spec["replicas"] = 1
            pod = spec["template"]["spec"]
            if pod["serviceAccountName"] != SERVICE or len(pod["containers"]) != 1:
                sys.exit("Unexpected GPU Config Pod template")
            container = pod["containers"][0]
            image = image_override or container.get("image", "")
            if not image or image.startswith("quay.io/eformat/gpu-config-plugin"):
                sys.exit("Set gpu-config-values.yaml or GPU_SHOWROOM_CONFIG_IMAGE to the scoped backend image")
            container["image"] = image
            container["imagePullPolicy"] = "IfNotPresent"
            container.setdefault("env", []).append({"name": "SHOWROOM_NODE", "value": node})
            if pull_secret:
                pod["imagePullSecrets"] = [{"name": pull_secret}]
        output.append(doc)
    if sorted(doc["kind"] for doc in output) != sorted(allowed):
        sys.exit("GPU Config expects exactly one Deployment, Service, ServiceAccount and ConsolePlugin")
    yaml.safe_dump_all([*output, *rules_for_node(node)], sys.stdout, explicit_start=True, sort_keys=False)


if __name__ == "__main__":
    main()

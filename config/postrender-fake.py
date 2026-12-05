#!/usr/bin/env python3
"""Scope the vendored Fake GPU Operator chart to dedicated Showroom workers."""

import os
import re
import sys

try:
    import yaml
except ModuleNotFoundError:
    sys.exit("fake GPU post-renderer requires PyYAML for Python 3")


NAMESPACE = "gpu-operator"
POOL_KEY = "gpulab.example.com/pool"
POOL_NAME = "showroom"
PREFIX = "gpu-showroom-"
DAEMONSETS = {"device-plugin", "nvidia-dcgm-exporter"}
CLUSTER_ROLES = {
    "fake-device-plugin": "nvidia-device-plugin",
    "fake-status-exporter": "status-exporter",
    "fake-status-updater": "status-updater",
    "topology-server": "topology-server",
}
CONTROLLERS = {"status-updater", "topology-server"}
NAMESPACED_KINDS = {
    "ConfigMap", "DaemonSet", "Deployment", "Role", "RoleBinding",
    "Service", "ServiceAccount",
}


def selected_nodes():
    names = [name.strip() for name in os.environ.get("GPU_SHOWROOM_NODES", "").split(",")]
    dns_label = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
    if any(not name or len(name) > 253 or not all(
        dns_label.fullmatch(label) for label in name.split(".")
    ) for name in names):
        raise ValueError("set GPU_SHOWROOM_NODES to a comma-separated list of exact Node names")
    return sorted(set(names))


def role_binding(name, role_kind, role_name, service_accounts):
    return {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "RoleBinding",
        "metadata": {"name": name, "namespace": NAMESPACE},
        "roleRef": {
            "apiGroup": "rbac.authorization.k8s.io",
            "kind": role_kind,
            "name": role_name,
        },
        "subjects": [
            {"kind": "ServiceAccount", "name": account, "namespace": NAMESPACE}
            for account in service_accounts
        ],
    }


def scope_daemonset(document, names):
    pod = document["spec"]["template"]["spec"]
    pod["nodeSelector"] = {POOL_KEY: POOL_NAME}
    pod["affinity"] = {
        "nodeAffinity": {
            "requiredDuringSchedulingIgnoredDuringExecution": {
                "nodeSelectorTerms": [
                    {"matchFields": [{"key": "metadata.name", "operator": "In", "values": [name]}]}
                    for name in names
                ],
            },
        },
    }
    pod["tolerations"] = [{
        "key": POOL_KEY, "operator": "Equal", "value": POOL_NAME, "effect": "NoSchedule",
    }]


def scope_cluster_role(document, name, names):
    namespaced_rules = []
    cluster_rules = []
    for rule in document["rules"]:
        resources = rule.get("resources", [])
        if resources == ["configmaps"] and rule["apiGroups"] == [""]:
            namespaced_rules.append(rule)
            continue
        if resources == ["nodes"]:
            if name == "fake-status-exporter":
                # This writes only the simulated inventory labels on its own node.
                rule["resourceNames"] = names
            else:
                rule["verbs"] = [verb for verb in rule["verbs"] if verb in {"get", "list", "watch"}]
        elif resources == ["nodes/status"] and name == "fake-device-plugin":
            rule["resourceNames"] = names
        cluster_rules.append(rule)

    scoped_name = PREFIX + name
    document["metadata"]["name"] = scoped_name
    document["rules"] = cluster_rules
    result = [document] if cluster_rules else []
    if namespaced_rules:
        result.append({
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "Role",
            "metadata": {"name": scoped_name, "namespace": NAMESPACE},
            "rules": namespaced_rules,
        })
        result.append(role_binding(scoped_name, "Role", scoped_name, [CLUSTER_ROLES[name]]))
    return result


def configure_images(document):
    secret = os.environ.get("GPU_SHOWROOM_PULL_SECRET")
    pod = document["spec"]["template"]["spec"]
    if secret:
        pod["imagePullSecrets"] = [{"name": secret}]
    else:
        pod.pop("imagePullSecrets", None)


def render(documents, names):
    output = []
    seen = set()
    for document in documents:
        kind = document["kind"]
        metadata = document["metadata"]
        name = metadata["name"]
        seen.add((kind, name))

        # These chart objects are only used to export metrics for virtual nodes.
        if (kind, name) in {
            ("Deployment", "nvidia-dcgm-exporter-kwok"),
            ("Service", "nvidia-dcgm-exporter-kwok"),
        } or (
            (kind, name) == ("Deployment", "nvidia-dcgm-exporter")
            and document["spec"]["replicas"] == 0
        ):
            continue

        if kind in {"ClusterRole", "ClusterRoleBinding"}:
            if name not in CLUSTER_ROLES:
                raise ValueError(f"unexpected cluster-scoped object {kind}/{name}")
            if kind == "ClusterRole":
                output.extend(scope_cluster_role(document, name, names))
            elif name != "topology-server":
                document["roleRef"]["name"] = PREFIX + document["roleRef"]["name"]
                metadata["name"] = PREFIX + name
                output.append(document)
            continue

        if kind not in NAMESPACED_KINDS:
            raise ValueError(f"unexpected {kind}/{name}; render only the vendored fake chart")
        if metadata.get("namespace", NAMESPACE) != NAMESPACE:
            raise ValueError(f"{kind}/{name} must use namespace {NAMESPACE}")
        metadata["namespace"] = NAMESPACE

        if kind == "DaemonSet":
            if name not in DAEMONSETS:
                raise ValueError(f"unexpected DaemonSet/{name}")
            scope_daemonset(document, names)
            configure_images(document)
        elif kind == "Deployment":
            if name not in CONTROLLERS:
                raise ValueError(f"unexpected Deployment/{name}")
            if name == "status-updater":
                environment = document["spec"]["template"]["spec"]["containers"][0]["env"]
                if not any(item["name"] == "DISABLE_NODE_LABELING" and item.get("value") == "true"
                           for item in environment):
                    raise ValueError("set statusUpdater.disableNodeLabeling=true in fake-values.yaml")
            configure_images(document)
        elif (kind, name) == ("ConfigMap", "topology"):
            topology = yaml.safe_load(document["data"]["topology.yml"])
            if topology.get("nodePoolLabelKey") != POOL_KEY or set(topology["nodePools"]) != {POOL_NAME}:
                raise ValueError("topology must use only the dedicated Showroom pool")
        output.append(document)

    required = {("ConfigMap", "topology")}
    required.update(("DaemonSet", name) for name in DAEMONSETS)
    required.update(("Deployment", name) for name in CONTROLLERS)
    required.update(("ClusterRole", name) for name in CLUSTER_ROLES)
    required.update(("ClusterRoleBinding", name) for name in CLUSTER_ROLES)
    if missing := required - seen:
        raise ValueError(f"missing expected fake chart resources: {sorted(missing)}")

    output.append(role_binding(
        PREFIX + "privileged-scc", "ClusterRole", "system:openshift:scc:privileged",
        ["nvidia-device-plugin", "status-exporter"],
    ))
    return output


if __name__ == "__main__":
    try:
        manifest = render([doc for doc in yaml.safe_load_all(sys.stdin) if doc], selected_nodes())
        yaml.safe_dump_all(manifest, sys.stdout, explicit_start=True, sort_keys=False)
    except (KeyError, TypeError, ValueError, yaml.YAMLError) as error:
        sys.exit(f"fake GPU post-renderer: {error}")

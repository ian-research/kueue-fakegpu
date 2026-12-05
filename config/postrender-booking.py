#!/usr/bin/env python3
import os
import sys

import yaml


NAMESPACE = "showroom-booking"
PLUGIN = "gpu-booking-plugin"
ROLE = "showroom-booking"
PROJECTS = ["showroom-user1", "showroom-user2"]
RBAC_GROUP = "rbac.authorization.k8s.io"
RESERVED_PROFILES = [
    "reserved-gpu", "reserved-mig-189gb", "reserved-mig-93gb", "reserved-mig-47gb",
    "reserved-mig-23gb",
]


def new_doc(kind, name, namespace=None, **payload):
    api_version = "v1" if kind == "Namespace" else f"{RBAC_GROUP}/v1"
    metadata = {"name": name}
    if namespace is not None:
        metadata["namespace"] = namespace
    return {"apiVersion": api_version, "kind": kind, "metadata": metadata, **payload}


def access(groups, resources, verbs, names=None):
    rule = {"apiGroups": groups, "resources": resources, "verbs": verbs}
    if names is not None:
        rule["resourceNames"] = names
    return rule


def binding(name, kind, role_kind, namespace=None):
    return new_doc(
        kind,
        name,
        namespace,
        roleRef={"apiGroup": RBAC_GROUP, "kind": role_kind, "name": name},
        subjects=[{"kind": "ServiceAccount", "name": PLUGIN, "namespace": NAMESPACE}],
    )


def scoped_roles():
    result = [
        new_doc(
            "ClusterRole",
            ROLE,
            rules=[
                access(["authentication.k8s.io"], ["tokenreviews"], ["create"]),
                access(["authorization.k8s.io"], ["subjectaccessreviews"], ["create"]),
                access([""], ["namespaces"], ["get"], PROJECTS),
                access(["kueue.x-k8s.io"], ["cohorts"], ["get", "patch"], ["showroom-gpu"]),
                access(["kueue.x-k8s.io"], ["clusterqueues"], ["get", "patch"],
                       ["showroom-reserved-user1", "showroom-reserved"]),
            ],
        ),
        binding(ROLE, "ClusterRoleBinding", "ClusterRole"),
    ]
    for ns in PROJECTS:
        result.extend([
            new_doc("Role", ROLE, ns, rules=[
                access(["kueue.x-k8s.io"], ["localqueues", "workloads"], ["list"]),
                access(["infrastructure.opendatahub.io"], ["hardwareprofiles"], ["create"]),
                access(["infrastructure.opendatahub.io"], ["hardwareprofiles"],
                       ["get", "patch", "delete"], RESERVED_PROFILES),
            ]),
            binding(ROLE, "RoleBinding", "Role", ns),
        ])
    return result


def main():
    image_override = os.environ.get("GPU_SHOWROOM_BOOKING_IMAGE", "")
    user1 = os.environ.get("GPU_SHOWROOM_BOOKING_USER1", "")
    user2 = os.environ.get("GPU_SHOWROOM_BOOKING_USER2", "")
    pull_secret = os.environ.get("GPU_SHOWROOM_PULL_SECRET", "")
    if not user1 or not user2 or user1 == user2:
        sys.exit("Set GPU_SHOWROOM_BOOKING_USER1 and GPU_SHOWROOM_BOOKING_USER2 to distinct login names")
    expected = {
        "ServiceAccount": PLUGIN,
        "Service": PLUGIN,
        "ConsolePlugin": PLUGIN,
        "Deployment": PLUGIN,
        "PersistentVolumeClaim": f"{PLUGIN}-data",
        "ConfigMap": f"{PLUGIN}-gpu-config",
    }
    discard = {"Role", "RoleBinding", "ClusterRole", "ClusterRoleBinding"}
    output = []
    for doc in yaml.safe_load_all(sys.stdin):
        if not doc or doc["kind"] in discard:
            continue
        kind = doc["kind"]
        if expected.get(kind) != doc["metadata"]["name"]:
            sys.exit(f"Unexpected object in GPU Booking chart: {kind}/{doc['metadata']['name']}")
        if kind != "ConsolePlugin":
            if doc["metadata"].get("namespace", NAMESPACE) != NAMESPACE:
                sys.exit(f"GPU Booking chart must be rendered in namespace {NAMESPACE}")
            doc["metadata"]["namespace"] = NAMESPACE
        if kind == "Deployment":
            spec = doc["spec"]
            spec["replicas"] = 1
            spec["strategy"] = {"type": "Recreate"}
            pod = spec["template"]["spec"]
            if pod["serviceAccountName"] != PLUGIN or len(pod["containers"]) != 1:
                sys.exit("Unexpected GPU Booking Pod template")
            container = pod["containers"][0]
            image = image_override or container.get("image", "")
            if not image or image.startswith("quay.io/eformat/gpu-booking-plugin"):
                sys.exit("Set booking-values.yaml or GPU_SHOWROOM_BOOKING_IMAGE to the scoped backend image")
            container["image"] = image
            container["imagePullPolicy"] = "IfNotPresent"
            if not any(v.get("name") == "gpu-config" for v in pod.get("volumes", [])):
                sys.exit("A static Showroom GPU inventory ConfigMap is required")
            container.setdefault("env", []).extend([
                {"name": "SHOWROOM_USER1", "value": user1},
                {"name": "SHOWROOM_USER2", "value": user2},
            ])
            if pull_secret:
                pod["imagePullSecrets"] = [{"name": pull_secret}]
        output.append(doc)
    if sorted(doc["kind"] for doc in output) != sorted(expected):
        sys.exit("GPU Booking expects exactly one object of each kind in the allowlist")
    yaml.safe_dump_all([*output, *scoped_roles()], sys.stdout, explicit_start=True, sort_keys=False)


if __name__ == "__main__":
    main()

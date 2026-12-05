#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 ]]; then
  printf 'Usage: bash preflight.sh <oc-context> <dedicated-cpu-worker>\n' >&2
  exit 2
fi

context=$1
node=$2
lab() { oc --context "$context" --request-timeout=20s "$@"; }

node_file=$(mktemp)
trap 'rm -f "$node_file"' EXIT
lab get node "$node" -o json > "$node_file"

if ! jq -e '
  .metadata.labels as $labels
  | ($labels | has("node-role.kubernetes.io/worker"))
  and ($labels | has("node-role.kubernetes.io/master") | not)
  and ($labels | has("node-role.kubernetes.io/control-plane") | not)
  and ($labels["nvidia.com/gpu.present"] != "true")
  and ($labels | to_entries | all(.value != "true" or (.key | test("^feature\\.node\\.kubernetes\\.io/pci-.*10de.*\\.present$") | not)))
  and ([.status.capacity, .status.allocatable] | map(. // {} | to_entries[]) |
       all((.key | test("^nvidia\\.com/(gpu|mig-.*)$") | not) or .value == "0"))
  and (.status.conditions | any(.type == "Ready" and .status == "True"))
  and (.spec.unschedulable != true)
  and ($labels["gpulab.example.com/pool"] == null or $labels["gpulab.example.com/pool"] == "showroom")
  and ($labels["run.ai/simulated-gpu-node-pool"] == null)
' "$node_file" >/dev/null; then
  printf '%s does not meet the pre-enrollment checks for a dedicated CPU worker.\n' "$node" >&2
  exit 1
fi

node_uid=$(jq -er '.metadata.uid | select(length > 0)' "$node_file")
bound_pods=$(lab get pods -A --field-selector "spec.nodeName=$node" -o json |
  jq -r --arg node "$node" --arg node_uid "$node_uid" '
    def crio_mirror:
      .metadata.namespace == "openshift-machine-config-operator"
      and .metadata.name == ("kube-rbac-proxy-crio-" + $node)
      and .metadata.annotations["kubernetes.io/config.source"] == "file"
      and ((.metadata.annotations["kubernetes.io/config.mirror"] // "") | length > 0)
      and .spec.hostNetwork == true
      and ([.spec.containers[].name] == ["kube-rbac-proxy-crio"])
      and any(.metadata.ownerReferences[]?;
        .apiVersion == "v1" and .kind == "Node" and .name == $node and
        .uid == $node_uid and .controller == true);
    .items[] | select(.status.phase != "Succeeded" and .status.phase != "Failed") |
    select(.metadata.namespace == "nvidia-gpu-operator" or
           ((any(.metadata.ownerReferences[]?; .kind == "DaemonSet") | not) and
            (crio_mirror | not))) |
    [.metadata.namespace, .metadata.name] | @tsv')
if [[ -n "$bound_pods" ]]; then
  printf 'Active application or NVIDIA Pods are bound to %s:\n%s\n' "$node" "$bound_pods" >&2
  exit 1
fi

if ! lab get nodes -l gpulab.example.com/pool=showroom -o json |
  jq -e --arg node "$node" 'all(.items[]; .metadata.name == $node)' >/dev/null; then
  printf 'The Showroom pool must contain only the selected worker.\n' >&2
  exit 1
fi

if ! lab get resourceslices.resource.k8s.io -o json |
  jq -e --arg node "$node" 'all(.items[];
    .spec.driver != "gpu.nvidia.com" or .spec.nodeName != $node)' >/dev/null; then
  printf 'An NVIDIA DRA ResourceSlice refers to %s.\n' "$node" >&2
  exit 1
fi

policy=$(
  lab -n openshift-kueue-operator get kueue.kueue.openshift.io cluster -o json |
    jq -er '
      .spec.config as $config |
      if (($config.preemption.preemptionPolicy // "Classical") == "Classical")
         and ((["BatchJob", "Pod", "Deployment", "StatefulSet"] - ($config.integrations.frameworks // [])) | length == 0)
      then "Classical"
      else error("Kueue must already have Classical and BatchJob, Pod, Deployment, StatefulSet integrations")
      end'
)
printf 'Kueue preemption: %s\n' "$policy"
lab get --raw /apis/kueue.x-k8s.io/v1beta2 | jq -er '.groupVersion'

namespace_owner=$(
  lab get namespace gpu-operator --ignore-not-found \
    -o 'jsonpath={.metadata.labels.gpulab\.example\.com/owner}{"\n"}{.metadata.name}'
)
if [[ -n "$namespace_owner" && "$namespace_owner" != $'showroom\ngpu-operator' ]]; then
  printf 'The gpu-operator namespace already exists without the Showroom ownership label.\n' >&2
  exit 1
fi

printf 'Target: %s (%s)\n' "$node" "$context"
jq -r '"Allocatable: CPU \(.status.allocatable.cpu), memory \(.status.allocatable.memory)"' "$node_file"
lab get runtimeclasses.node.k8s.io \
  -o 'custom-columns=NAME:.metadata.name,HANDLER:.handler'

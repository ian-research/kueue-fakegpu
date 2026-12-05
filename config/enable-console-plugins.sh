#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
  printf 'Usage: bash enable-console-plugins.sh <oc-context>\n' >&2
  exit 2
fi

context=$1
lab() { oc --context "$context" --request-timeout=20s "$@"; }

lab get consoleplugins.console.openshift.io gpu-config-plugin gpu-booking-plugin -o name
patch=$(
  lab get consoles.operator.openshift.io cluster -o json |
    jq -c '
      (.spec.plugins // []) as $active |
      (["gpu-booking-plugin", "gpu-config-plugin"] - $active) as $new |
      if ($new | length) == 0 then []
      else [
        {op:"test", path:"/metadata/resourceVersion", value:.metadata.resourceVersion},
        {op:"add", path:"/spec/plugins", value:($active + $new)}
      ] end'
)
if [[ "$patch" != '[]' ]]; then
  lab patch consoles.operator.openshift.io cluster --type=json --patch "$patch"
fi
lab get consoles.operator.openshift.io cluster -o 'jsonpath={.spec.plugins}{"\n"}'

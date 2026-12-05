#!/usr/bin/env bash
set -euo pipefail

project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
upstream_dir="$project_dir/.upstream"
upstream_repo=https://github.com/rhpds/gpu-resource-mgmt-automation.git
revision=ff9c0e9c2fe8de6029c0844e7d24f050245f443f

if [[ -d "$upstream_dir/.git" ]]; then
  current=$(git -C "$upstream_dir" rev-parse HEAD)
  if [[ "$current" != "$revision" ]]; then
    printf '%s is at %s, expected %s\n' "$upstream_dir" "$current" "$revision" >&2
    exit 1
  fi
  printf '%s\n' "$upstream_dir"
  exit 0
fi

if [[ -e "$upstream_dir" ]]; then
  printf '%s already exists\n' "$upstream_dir" >&2
  exit 1
fi

staging=$(mktemp -d "$project_dir/.upstream.XXXXXX")
trap 'rm -rf -- "$staging"' EXIT
git -C "$staging" init --quiet
git -C "$staging" remote add origin "$upstream_repo"
git -C "$staging" fetch --quiet --depth=1 origin "$revision"
git -C "$staging" checkout --quiet --detach "$revision"
test "$(git -C "$staging" rev-parse HEAD)" = "$revision"
mv -- "$staging" "$upstream_dir"
printf '%s\n' "$upstream_dir"

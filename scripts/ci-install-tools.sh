#!/usr/bin/env bash
# Install pinned CLI tools on a Linux CI runner, verifying SHA-256 checksums.
# Versions/checksums come from the workflow env (single place to bump).
#   scripts/ci-install-tools.sh helm kubeconform kind
set -euo pipefail
dest=/usr/local/bin
tmp="$(mktemp -d)"
cd "$tmp"
verify() { echo "$2  $1" | sha256sum -c - >/dev/null; }

for tool in "$@"; do
  case "$tool" in
    helm)
      f="helm-v${HELM_VERSION}-linux-amd64.tar.gz"
      curl -fsSLO "https://get.helm.sh/$f" && verify "$f" "$HELM_SHA256"
      tar xzf "$f" && sudo install linux-amd64/helm "$dest/helm" ;;
    kubeconform)
      f=kubeconform-linux-amd64.tar.gz
      curl -fsSLO "https://github.com/yannh/kubeconform/releases/download/v${KUBECONFORM_VERSION}/$f"
      verify "$f" "$KUBECONFORM_SHA256"
      tar xzf "$f" kubeconform && sudo install kubeconform "$dest/kubeconform" ;;
    kind)
      curl -fsSLo kind "https://github.com/kubernetes-sigs/kind/releases/download/v${KIND_VERSION}/kind-linux-amd64"
      verify kind "$KIND_SHA256" && sudo install kind "$dest/kind" ;;
    *) echo "unknown tool $tool" >&2; exit 1 ;;
  esac
  echo "installed $tool"
done

#!/usr/bin/env bash
set -euo pipefail
if [[ "${1:-}" != --confirm ]]; then
  echo 'Deletes ONLY kind cluster weather-pipeline and ALL its disposable PVC data.'
  echo 'Run: bash scripts/k8s-down.sh --confirm'
  exit 1
fi
export KIND_EXPERIMENTAL_PROVIDER=docker
kind delete cluster --name weather-pipeline

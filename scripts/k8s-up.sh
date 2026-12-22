#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export KIND_EXPERIMENTAL_PROVIDER=docker
cluster=weather-pipeline
context=kind-weather-pipeline
# Git Bash otherwise rewrites Linux container paths passed to native tools.
export MSYS_NO_PATHCONV=1
for tool in docker kind kubectl; do command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }; done
docker info >/dev/null
if [[ ! -f k8s/secret.yaml ]] || grep -q REPLACE_WITH k8s/secret.yaml; then
  echo 'Create k8s/secret.yaml from secret.example.yaml with matching random credentials first.' >&2
  exit 1
fi
clusters=$(kind get clusters)
if ! grep -qx "$cluster" <<<"$clusters"; then
  kind create cluster --name "$cluster" --kubeconfig k8s/.kubeconfig --wait 180s
else
  kind export kubeconfig --name "$cluster" --kubeconfig k8s/.kubeconfig
fi
k=(kubectl --kubeconfig k8s/.kubeconfig --context "$context")
docker build -t weather-pipeline:dev .
kind load docker-image weather-pipeline:dev --name "$cluster"
"${k[@]}" apply -f k8s/namespace.yaml
"${k[@]}" apply -f k8s/configmap.yaml
# Avoid the kubectl last-applied annotation copying stringData credentials.
"${k[@]}" apply --server-side -f k8s/secret.yaml
"${k[@]}" apply -f k8s/postgres.yaml
"${k[@]}" rollout status statefulset/weather-db -n weather-pipeline --timeout=180s
api_exists=$("${k[@]}" get deployment weather-api -n weather-pipeline --ignore-not-found -o name)
"${k[@]}" apply -f k8s/api.yaml
# A locally rebuilt :dev tag needs new Pods; Recreate prevents overlap.
if [[ -n "$api_exists" ]]; then
  "${k[@]}" rollout restart deployment/weather-api -n weather-pipeline
fi
"${k[@]}" rollout status deployment/weather-api -n weather-pipeline --timeout=360s
echo 'Access: kubectl --kubeconfig k8s/.kubeconfig --context kind-weather-pipeline -n weather-pipeline port-forward --address 127.0.0.1 svc/weather-api 8000:8000'

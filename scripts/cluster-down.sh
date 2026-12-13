#!/usr/bin/env bash
# Delete the local cluster (all data in it is lost). .env is kept.
set -euo pipefail
kind delete cluster --name reelfarm

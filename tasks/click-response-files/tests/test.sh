#!/bin/bash
# Harbor verifier entry point. Runs from the task working directory (/app).
set -uo pipefail
mkdir -p /logs/verifier
cd /app
if ! python /tests/grade.py; then
  echo "grader crashed" >&2
  [ -s /logs/verifier/reward.txt ] || echo 0 > /logs/verifier/reward.txt
fi

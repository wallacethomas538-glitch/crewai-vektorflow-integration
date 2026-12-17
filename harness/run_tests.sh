#!/bin/sh
# Run the 40 crewAI x VektorFlow workflow integration tests against loopback
# provider clones (no API keys, no external network).
cd "$(dirname "$0")" || exit 1
exec /root/cvenv/bin/python -m pytest -q test_workflows.py -p no:cacheprovider "$@"

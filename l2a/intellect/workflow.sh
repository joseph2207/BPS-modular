#!/bin/bash
# Arguments the platform might add are ignored. -s: tini is not PID 1 here, so it reaps BPS's processes itself.
exec /opt/conda/envs/orchestrator/bin/tini -s -g -- /opt/conda/envs/orchestrator/bin/python -m bpsrun l2a

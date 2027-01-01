# ESA MAAP Processing (Intellect) service "BPS L2A: L1C to L2A".
# Paste this file and workflow.sh into the service's Sources tab (tick Executable for workflow.sh), then Build.
ARG BASE_IMAGE=ghcr.io/joseph2207/bps-modular-l2a:latest
FROM ${BASE_IMAGE}
USER root
COPY workflow.sh /opt/bps/workflow.sh
RUN chmod 755 /opt/bps/workflow.sh
ENTRYPOINT ["/opt/bps/workflow.sh"]

# ESA MAAP Processing (Intellect) service "BPS L1: Level 0 to L1A and L1B".
# Paste this file and workflow.sh into the service's Sources tab (tick Executable for workflow.sh), then Build.
ARG BASE_IMAGE=ghcr.io/joseph2207/bps-modular:latest
FROM ${BASE_IMAGE}
USER root
COPY workflow.sh /opt/bps/workflow.sh
RUN chmod 755 /opt/bps/workflow.sh
ENTRYPOINT ["/opt/bps/workflow.sh"]

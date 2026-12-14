# Ubuntu 24.04 with Python and curl, including native Apple Silicon support.
FROM buildpack-deps:noble-scm
WORKDIR /toolkit
COPY health.sh monitor.py history.py config.json smoke_test.py ./
RUN mkdir output && chown 65534:65534 output
USER 65534:65534
RUN --network=none bash -n health.sh && python3 smoke_test.py
CMD ["python3", "smoke_test.py"]

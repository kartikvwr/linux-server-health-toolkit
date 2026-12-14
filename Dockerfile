# Ubuntu 24.04 with curl and Python already installed. No apt mirror is needed.
FROM buildpack-deps:noble-scm
WORKDIR /toolkit
COPY health.sh smoke_test.py ./
USER 65534:65534
RUN --network=none bash -n health.sh && python3 smoke_test.py
CMD ["python3", "smoke_test.py"]

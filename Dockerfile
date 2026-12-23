FROM node:24-slim AS node
FROM python:3.13-slim
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN apt-get update && apt-get install -y --no-install-recommends strace git libcap2-bin \
 && setcap cap_sys_ptrace+ep /usr/bin/strace && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pytest==9.2.0 && python -m compileall -q /usr/local/lib/python3.13
RUN useradd -m app
COPY . /app
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app
USER app

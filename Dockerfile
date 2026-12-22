FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends strace git libcap2-bin \
 && setcap cap_sys_ptrace+ep /usr/bin/strace && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pytest==9.2.0 && python -m compileall -q /usr/local/lib/python3.13
RUN useradd -m app
COPY . /app
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app
USER app

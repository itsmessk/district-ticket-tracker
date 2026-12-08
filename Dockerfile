FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
# Mount config.yaml at /data/config.yaml and pass secrets as env vars (Railway/Fly/any VPS).
WORKDIR /data
ENTRYPOINT ["ticketwatch"]
CMD ["run", "-c", "/data/config.yaml", "--state", "/data/state.json"]

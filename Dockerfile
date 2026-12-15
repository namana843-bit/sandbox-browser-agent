# The sandbox: Chromium plus the agent, nothing from the host except what you mount
# or pass as environment variables.
FROM mcr.microsoft.com/playwright/python:v1.48.0-jammy
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY sbagent ./sbagent
COPY scripts ./scripts
COPY tests ./tests

# Runs, downloads, uploads and saved sessions live on mounted volumes, never in the image.
RUN mkdir -p /app/runs /app/uploads /app/downloads /app/state
ENV SBAGENT_STATE_DIR=/app/state SBAGENT_DOWNLOADS_DIR=/app/downloads

ENTRYPOINT ["python", "-m", "sbagent"]

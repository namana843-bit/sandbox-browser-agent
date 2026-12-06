# The sandbox: Chromium + the agent, nothing from the host except what you mount or pass as env.
FROM mcr.microsoft.com/playwright/python:v1.48.0-jammy
WORKDIR /app
COPY sbagent ./sbagent
RUN pip install --no-cache-dir playwright==1.48.0
ENTRYPOINT ["python", "-m", "sbagent"]

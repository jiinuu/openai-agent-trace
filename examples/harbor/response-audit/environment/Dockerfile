FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 ripgrep curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g @openai/codex@0.174.0
WORKDIR /app
COPY response.json /app/response.json

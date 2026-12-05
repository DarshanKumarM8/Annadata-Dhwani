# Web front: builds the React app, then Caddy serves it and proxies the API (HTTPS from Let's Encrypt).
# Build from the repo root:  docker build -f frontend/Dockerfile .
FROM --platform=$BUILDPLATFORM node:22-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# no VITE_API_BASE / VITE_WS_BASE: the built site talks to its own address
RUN rm -f .env.local && npm run build

FROM caddy:2-alpine
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv/www

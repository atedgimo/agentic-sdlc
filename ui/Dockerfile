# Live UI: static React build served by nginx, which also proxies /api/ to the orchestrator
# (SSE needs proxy_buffering off — see nginx.conf.template).
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.29-alpine
# the official image renders /etc/nginx/templates/*.template with envsubst at start-up
ENV ORCHESTRATOR_URL=http://orchestrator.asdlc.svc.cluster.local:8080
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080

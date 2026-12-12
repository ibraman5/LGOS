# Build the React app, then serve it with Nginx (which also proxies /api to the backend).
FROM node:22-alpine AS build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine
COPY deploy/nginx/nginx.conf /etc/nginx/conf.d/default.conf
COPY deploy/nginx/lgos-app.inc /etc/nginx/conf.d/lgos-app.inc
COPY --from=build /src/dist /usr/share/nginx/html
EXPOSE 80 443

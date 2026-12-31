# Stage 1: build the static bundle
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# Stage 2: nginx serves the bundle and proxies /api to the api container
FROM nginx:1.27-alpine
COPY nginx/headers.conf /etc/nginx/snippets/taskflow-headers.conf
COPY nginx/locations.conf /etc/nginx/snippets/taskflow-locations.conf
COPY nginx/http.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80 443
# 127.0.0.1, because localhost is ::1 here and nginx listens on IPv4. With HTTPS it is redirected to
# a certificate made for the server's own name.
HEALTHCHECK --interval=15s --timeout=3s --retries=5 \
  CMD wget --no-check-certificate -qO- http://127.0.0.1/ >/dev/null || exit 1

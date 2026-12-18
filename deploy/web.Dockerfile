FROM node:22-alpine AS build

WORKDIR /web

COPY services/web/package.json services/web/package-lock.json ./
RUN npm ci

COPY services/web/ ./
ARG VITE_API_BASE=
ENV VITE_API_BASE=${VITE_API_BASE}
RUN npm run build

FROM nginx:alpine

COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist /usr/share/nginx/html

EXPOSE 80

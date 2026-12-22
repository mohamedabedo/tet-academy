# Renderer: Chromium via Playwright, in its own container so a browser can never take the API down.
FROM mcr.microsoft.com/playwright:v1.63.0-noble
ENV NODE_ENV=production RENDERER_PORT=3100
WORKDIR /srv
COPY renderer/package.json ./
RUN npm install --omit=dev --no-audit --no-fund
COPY renderer/server.js ./
USER pwuser
EXPOSE 3100
CMD ["node", "server.js"]

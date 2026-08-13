FROM node:22.18-alpine

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

USER node
EXPOSE 4173
CMD ["npm", "exec", "vite", "preview", "--", "--host", "0.0.0.0", "--port", "4173"]

FROM node:20-alpine
WORKDIR /srv/legacy
COPY package*.json ./
RUN npm install --omit=dev
COPY server.js ./
USER node
EXPOSE 3001
CMD ["npm","start"]

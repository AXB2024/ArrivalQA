# The tag must match the @playwright/test version in package.json.
FROM mcr.microsoft.com/playwright:v1.66.1-noble

WORKDIR /e2e

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

CMD ["npm", "test"]

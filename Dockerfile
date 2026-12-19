# TrendHunt web app and API. Pair it with the Obscura browser (see docker-compose.yml).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY trendhunt ./trendhunt
RUN pip install .

# Optional: bundle Playwright's Chromium as a fallback browser (adds about 400 MB).
#   docker build --build-arg WITH_CHROMIUM=true -t trendhunt .
ARG WITH_CHROMIUM=false
RUN if [ "$WITH_CHROMIUM" = "true" ]; then playwright install --with-deps chromium; fi

RUN useradd --create-home --uid 10001 trendhunt
USER trendhunt

EXPOSE 8080
CMD ["trendhunt", "serve", "--host", "0.0.0.0", "--port", "8080"]

FROM python:3.12-alpine AS builder

WORKDIR /app

# Build dependencies
RUN apk add --no-cache \
    build-base \
    zlib-dev \
    jpeg-dev \
    nodejs \
    npm

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy package files and build Tailwind CSS
COPY package.json tailwind.config.js ./
COPY static/input.css ./static/
COPY templates ./templates
RUN npm install && npm run build:css

FROM python:3.12-alpine

WORKDIR /app

# Build argument for app version (injected by CI) and environment variable for runtime
ARG APP_VERSION=dev
ENV SW_CACHE_VERSION=$APP_VERSION

# Runtime-only packages
RUN apk add --no-cache \
    ffmpeg \
    ghostscript \
    libjpeg-turbo \
    zlib \
    libstdc++

# Copy installed packages from builder
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copy application code
COPY . /app

# Copy built Tailwind CSS from builder
COPY --from=builder /app/static/output.css /app/static/output.css

# Ensure runtime writable directories exist even when excluded from build context
RUN mkdir -p /app/data /app/uploads /app/media /app/pdfs /app/temp

EXPOSE 5000

# One worker with many threads: every live camera viewer holds a thread, and one
# process lets all screens share a single connection per camera (and keeps PTZ
# movement leases in one place). Override with GUNICORN_WORKERS / GUNICORN_THREADS.
CMD ["sh", "-c", "exec gunicorn wsgi:app -w ${GUNICORN_WORKERS:-1} -k gthread --threads ${GUNICORN_THREADS:-64} --timeout 120 -b 0.0.0.0:5000 --access-logfile - --error-logfile -"]
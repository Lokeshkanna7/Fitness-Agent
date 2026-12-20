FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 fitness
COPY requirements-cloud.txt .
RUN pip install --no-cache-dir -r requirements-cloud.txt
COPY api api
COPY agent agent
COPY calculations calculations
COPY database database
COPY fitness fitness
COPY nutrition nutrition
COPY progress progress
USER fitness
EXPOSE 10000
CMD ["python", "-m", "api.hosted"]

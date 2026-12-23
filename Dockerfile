FROM python:3.12-slim

WORKDIR /app
# Shared libraries that OpenCV and onnxruntime load at start-up.
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md alembic.ini ./
COPY src src
COPY migrations migrations
RUN pip install --no-cache-dir .

RUN useradd --system app
USER app
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn --factory foodlabel.api:create_app --host 0.0.0.0 --port 8000"]

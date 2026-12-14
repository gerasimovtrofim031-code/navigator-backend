FROM python:3.12-slim
WORKDIR /srv
COPY pyproject.toml .
COPY app/ app/
RUN python -m pip install --no-cache-dir .
RUN mkdir /state && chown 10001:10001 /state
USER 10001:10001
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "18081", "--workers", "1", "--no-access-log", "--proxy-headers", "--forwarded-allow-ips", "*"]

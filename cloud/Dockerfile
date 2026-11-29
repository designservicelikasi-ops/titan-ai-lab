FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY intelligence-python intelligence-python
COPY cloud cloud
COPY assets assets
RUN pip install --no-cache-dir -e ".[cloud]" && useradd -m titan && mkdir -p /var/lib/titan && chown titan /var/lib/titan
USER titan
ENV TITAN_HOME=/var/lib/titan
CMD ["uvicorn", "titan_cloud.server:from_env", "--factory", "--host", "0.0.0.0", "--port", "8080"]

FROM python:3.12-slim
WORKDIR /app
ADD --checksum=sha256:b21976e269cb4a771dd1c9d760ba49c4733c6ba0231dd9763b446ecdf7f38e7f https://raw.githubusercontent.com/midori01/agy-pool/7d093e9c561c896e05a6a54aa511134c94aef381/bin/agy-pool /usr/local/bin/agy-pool
COPY docker/upstream-LICENSE /usr/local/share/licenses/agy-pool/LICENSE
RUN chmod 755 /usr/local/bin/agy-pool && useradd --system --uid 10001 --create-home pool && install -d -m 700 -o pool -g pool /data
ENV AGY_GEMINI_DIR=/data PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY panel.py accounts.py ./
COPY docker/gateway.py docker/gateway.py
COPY static/ static/
USER pool
CMD ["python", "panel.py", "--port", "8788"]

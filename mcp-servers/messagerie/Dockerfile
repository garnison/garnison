# Serveur MCP de démonstration « messagerie » (garnison/mcp-messagerie).
FROM python:3.12-slim
RUN useradd --create-home --uid 10001 mcp && pip install --no-cache-dir "mcp>=2.3,<3"
COPY server.py /app/server.py
USER mcp
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "/app/server.py"]

# Serveur MCP mail (IMAP/SMTP) : garnison/mcp-mail. Aucun mot de passe dans l'image ni dans
# l'environnement : la passerelle MCP de Garnison le transmet à chaque requête.
FROM python:3.12-slim
RUN useradd --create-home --uid 10001 mcp && pip install --no-cache-dir "mcp>=2.3,<3"
COPY server.py /app/server.py
USER mcp
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "/app/server.py"]

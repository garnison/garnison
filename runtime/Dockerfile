# Image d'agent garnison/runtime-python : worker + boucle de modèle + outils MCP.
FROM python:3.12-slim
RUN useradd --create-home --uid 10001 agent
WORKDIR /src
COPY pyproject.toml LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir . && rm -rf /src
USER agent
WORKDIR /home/agent
ENV PYTHONUNBUFFERED=1
CMD ["garnison-agent"]

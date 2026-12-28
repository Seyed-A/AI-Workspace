FROM python:3.11-alpine

WORKDIR /app

RUN apk add --no-cache zsh bash curl git jq coreutils \
    && pip install --no-cache-dir flask flask-cors

COPY server.py /app/server.py
COPY index.html /app/index.html
COPY docker-compose.yml /app/compose.yaml

EXPOSE 8001

CMD ["python3", "/app/server.py"]

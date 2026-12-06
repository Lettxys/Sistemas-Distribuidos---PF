FROM python:3.11-slim
WORKDIR /app

COPY notificacoes/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY notificacoes/ .
CMD ["python", "-u", "consumer.py"]

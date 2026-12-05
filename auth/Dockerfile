FROM python:3.11-slim
WORKDIR /app

COPY auth/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# gera o codigo do gRPC a partir do .proto
COPY proto/ ./proto/
RUN python -m grpc_tools.protoc -I proto --python_out=. --grpc_python_out=. proto/auth.proto

COPY auth/ .
CMD ["python", "-u", "server.py"]

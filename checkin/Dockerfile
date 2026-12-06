FROM python:3.11-slim
WORKDIR /app

COPY checkin/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# precisa do proto de matriculas tambem, porque o check-in chama esse servico
COPY proto/ ./proto/
RUN python -m grpc_tools.protoc -I proto --python_out=. --grpc_python_out=. proto/checkin.proto proto/matriculas.proto

COPY checkin/ .
CMD ["python", "-u", "server.py"]

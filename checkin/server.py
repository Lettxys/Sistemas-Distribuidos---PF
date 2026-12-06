# Servico de Check-in
# Registra a entrada do aluno na academia. Antes de liberar, pergunta
# ao servico de Matriculas (por gRPC) se a matricula do aluno esta ativa.
import os
import time
import datetime
from concurrent import futures

import grpc
import psycopg2

import checkin_pb2
import checkin_pb2_grpc
import matriculas_pb2
import matriculas_pb2_grpc

DB_URL = os.getenv("DB_URL", "postgresql://postgres:postgres@localhost:5432/checkin_db")
MATRICULAS_ADDR = os.getenv("MATRICULAS_ADDR", "localhost:50052")
PORTA = os.getenv("PORTA", "50054")


def conectar_banco():
    for tentativa in range(30):
        try:
            conn = psycopg2.connect(DB_URL)
            conn.autocommit = True
            return conn
        except psycopg2.OperationalError:
            print("Banco ainda nao esta pronto, tentando de novo...")
            time.sleep(2)
    raise Exception("Nao foi possivel conectar no banco")


def criar_tabelas(conn):
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS checkins (
                id SERIAL PRIMARY KEY,
                aluno_id INTEGER NOT NULL,
                data_hora TIMESTAMP NOT NULL
            )
        """)


class CheckinService(checkin_pb2_grpc.CheckinServiceServicer):
    def __init__(self, conn):
        self.conn = conn
        # cliente gRPC para falar com o servico de Matriculas
        canal = grpc.insecure_channel(MATRICULAS_ADDR)
        self.matriculas = matriculas_pb2_grpc.MatriculasServiceStub(canal)

    def cursor(self):
        # se o postgres reiniciar, a conexao antiga morre; entao testa e reconecta
        try:
            with self.conn.cursor() as teste:
                teste.execute("SELECT 1")
        except psycopg2.Error:
            print("Conexao com o banco caiu, reconectando...")
            self.conn = conectar_banco()
        return self.conn.cursor()

    def FazerCheckin(self, request, context):
        try:
            resposta = self.matriculas.VerificarStatus(
                matriculas_pb2.AlunoRequest(aluno_id=request.aluno_id), timeout=5
            )
        except grpc.RpcError:
            return checkin_pb2.CheckinResponse(ok=False, mensagem="Servico de matriculas indisponivel")

        if resposta.status == "sem_matricula":
            return checkin_pb2.CheckinResponse(ok=False, mensagem="Acesso negado: aluno sem matricula")
        if resposta.status == "vencida":
            return checkin_pb2.CheckinResponse(
                ok=False, mensagem=f"Acesso negado: matricula vencida em {resposta.vencimento}"
            )

        agora = datetime.datetime.now()
        with self.cursor() as cur:
            cur.execute("INSERT INTO checkins (aluno_id, data_hora) VALUES (%s, %s)", (request.aluno_id, agora))

        print(f"Check-in liberado para o aluno {request.aluno_id}")
        return checkin_pb2.CheckinResponse(
            ok=True, mensagem="Check-in liberado. Bom treino!", data_hora=agora.strftime("%d/%m/%Y %H:%M")
        )


def main():
    conn = conectar_banco()
    criar_tabelas(conn)

    servidor = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    checkin_pb2_grpc.add_CheckinServiceServicer_to_server(CheckinService(conn), servidor)
    servidor.add_insecure_port(f"[::]:{PORTA}")
    servidor.start()
    print(f"Servico de Check-in rodando na porta {PORTA}")
    servidor.wait_for_termination()


if __name__ == "__main__":
    main()

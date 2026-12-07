# Servico de Aulas
# Cadastro de aulas coletivas, listagem das que tem vaga e reserva.
# A vaga e decrementada de forma atomica no banco, entao duas reservas
# ao mesmo tempo nunca passam do limite.
import os
import json
import time
from concurrent import futures

import grpc
import pika
import psycopg2

import aulas_pb2
import aulas_pb2_grpc

DB_URL = os.getenv("DB_URL", "postgresql://postgres:postgres@localhost:5432/aulas_db")
RABBIT_HOST = os.getenv("RABBIT_HOST", "localhost")
PORTA = os.getenv("PORTA", "50053")


def conectar_banco():
    for tentativa in range(30):
        try:
            return psycopg2.connect(DB_URL)
        except psycopg2.OperationalError:
            print("Banco ainda nao esta pronto, tentando de novo...")
            time.sleep(2)
    raise Exception("Nao foi possivel conectar no banco")


def criar_tabelas():
    conn = conectar_banco()
    with conn, conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS aulas (
                id SERIAL PRIMARY KEY,
                nome VARCHAR(50) NOT NULL,
                horario VARCHAR(30) NOT NULL,
                vagas INTEGER NOT NULL CHECK (vagas >= 0)
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS reservas (
                id SERIAL PRIMARY KEY,
                aula_id INTEGER REFERENCES aulas(id),
                aluno_id INTEGER NOT NULL,
                UNIQUE (aula_id, aluno_id)
            )
        """)
    conn.close()


def publicar_evento(routing_key, dados):
    conexao = pika.BlockingConnection(pika.ConnectionParameters(host=RABBIT_HOST))
    canal = conexao.channel()
    canal.exchange_declare(exchange="academia", exchange_type="topic", durable=True)
    canal.basic_publish(
        exchange="academia",
        routing_key=routing_key,
        body=json.dumps(dados),
        properties=pika.BasicProperties(delivery_mode=2),
    )
    conexao.close()
    print(f"Evento publicado: {routing_key} -> {dados}")


class AulasService(aulas_pb2_grpc.AulasServiceServicer):

    def CriarAula(self, request, context):
        if request.vagas <= 0:
            return aulas_pb2.AulaResponse(ok=False, mensagem="Numero de vagas invalido")
        if not request.nome.strip() or not request.horario.strip():
            return aulas_pb2.AulaResponse(ok=False, mensagem="Informe o nome e o horario da aula")
        conn = conectar_banco()
        with conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO aulas (nome, horario, vagas) VALUES (%s, %s, %s) RETURNING id",
                (request.nome, request.horario, request.vagas),
            )
            novo_id = cur.fetchone()[0]
        conn.close()
        print(f"Aula criada: {request.nome} {request.horario} ({request.vagas} vagas)")
        return aulas_pb2.AulaResponse(
            ok=True, id=novo_id, nome=request.nome, horario=request.horario,
            vagas=request.vagas, mensagem="Aula criada",
        )

    def ListarAulas(self, request, context):
        conn = conectar_banco()
        with conn, conn.cursor() as cur:
            cur.execute("SELECT id, nome, horario, vagas FROM aulas WHERE vagas > 0 ORDER BY horario")
            linhas = cur.fetchall()
        conn.close()
        aulas = [aulas_pb2.AulaResponse(ok=True, id=l[0], nome=l[1], horario=l[2], vagas=l[3]) for l in linhas]
        return aulas_pb2.ListaAulas(aulas=aulas)

    def ExcluirAula(self, request, context):
        conn = conectar_banco()
        try:
            with conn, conn.cursor() as cur:
                cur.execute("DELETE FROM aulas WHERE id = %s", (request.id,))
                if cur.rowcount == 0:
                    return aulas_pb2.AulaResponse(ok=False, mensagem="Aula nao encontrada")
        except psycopg2.errors.ForeignKeyViolation:
            # o banco nao deixa apagar uma aula que ja tem reserva
            return aulas_pb2.AulaResponse(ok=False, mensagem="Essa aula ja tem reservas")
        finally:
            conn.close()
        return aulas_pb2.AulaResponse(ok=True, id=request.id, mensagem="Aula excluida")

    def ListarReservas(self, request, context):
        # aulas que o aluno reservou (aqui entram as lotadas tambem)
        conn = conectar_banco()
        with conn, conn.cursor() as cur:
            cur.execute(
                """SELECT a.id, a.nome, a.horario, a.vagas FROM aulas a
                   JOIN reservas r ON r.aula_id = a.id
                   WHERE r.aluno_id = %s ORDER BY a.horario""",
                (request.aluno_id,),
            )
            linhas = cur.fetchall()
        conn.close()
        aulas = [aulas_pb2.AulaResponse(ok=True, id=l[0], nome=l[1], horario=l[2], vagas=l[3]) for l in linhas]
        return aulas_pb2.ListaAulas(aulas=aulas)

    def Reservar(self, request, context):
        conn = conectar_banco()
        try:
            with conn.cursor() as cur:
                # tudo dentro de uma transacao: ou faz as duas coisas ou nenhuma
                # o UPDATE com "vagas > 0" e atomico: o postgres trava a linha,
                # entao se duas pessoas reservarem juntas so uma pega a ultima vaga
                cur.execute(
                    "UPDATE aulas SET vagas = vagas - 1 WHERE id = %s AND vagas > 0 RETURNING nome, horario",
                    (request.aula_id,),
                )
                aula = cur.fetchone()
                if aula is None:
                    conn.rollback()
                    return aulas_pb2.ReservaResponse(ok=False, mensagem="Aula lotada ou inexistente")

                cur.execute(
                    "INSERT INTO reservas (aula_id, aluno_id) VALUES (%s, %s)",
                    (request.aula_id, request.aluno_id),
                )
            conn.commit()
        except psycopg2.errors.UniqueViolation:
            conn.rollback()  # desfaz o decremento da vaga tambem
            return aulas_pb2.ReservaResponse(ok=False, mensagem="Voce ja reservou essa aula")
        finally:
            conn.close()

        # avisa o servico de notificacoes sem esperar o email ser enviado
        try:
            publicar_evento("reserva.confirmada", {
                "aluno_id": request.aluno_id, "email": request.email,
                "aula": aula[0], "horario": aula[1],
            })
        except Exception as erro:
            print("Nao foi possivel publicar no RabbitMQ:", erro)

        return aulas_pb2.ReservaResponse(ok=True, mensagem=f"Reserva confirmada: {aula[0]} em {aula[1]}")


def main():
    criar_tabelas()
    servidor = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    aulas_pb2_grpc.add_AulasServiceServicer_to_server(AulasService(), servidor)
    servidor.add_insecure_port(f"[::]:{PORTA}")
    servidor.start()
    print(f"Servico de Aulas rodando na porta {PORTA}")
    servidor.wait_for_termination()


if __name__ == "__main__":
    main()

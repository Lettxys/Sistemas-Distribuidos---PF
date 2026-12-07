# Servico de Matriculas
# Cadastro de planos, matricula do aluno e controle de status (ativa/vencida).
# Tem uma rotina que roda de tempos em tempos e avisa (via RabbitMQ)
# quando o plano de algum aluno esta perto de vencer.
import os
import json
import time
import datetime
import threading
from concurrent import futures

import grpc
import pika
import psycopg2

import matriculas_pb2
import matriculas_pb2_grpc

DB_URL = os.getenv("DB_URL", "postgresql://postgres:postgres@localhost:5432/matriculas_db")
RABBIT_HOST = os.getenv("RABBIT_HOST", "localhost")
PORTA = os.getenv("PORTA", "50052")
DIAS_AVISO = int(os.getenv("DIAS_AVISO", "3"))          # avisa quando faltar 3 dias ou menos
INTERVALO_ROTINA = int(os.getenv("INTERVALO_ROTINA", "60"))  # em segundos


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
            CREATE TABLE IF NOT EXISTS planos (
                id SERIAL PRIMARY KEY,
                nome VARCHAR(50) NOT NULL,
                duracao_dias INTEGER NOT NULL,
                preco NUMERIC(10, 2) NOT NULL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS matriculas (
                id SERIAL PRIMARY KEY,
                aluno_id INTEGER NOT NULL,
                email VARCHAR(100) NOT NULL,
                plano_id INTEGER REFERENCES planos(id),
                data_inicio DATE NOT NULL,
                data_vencimento DATE NOT NULL,
                avisado BOOLEAN DEFAULT FALSE  
            )
        """)
        # planos padrao, so pra nao comecar vazio
        cur.execute("SELECT COUNT(*) FROM planos")
        if cur.fetchone()[0] == 0:
            cur.execute("""
                INSERT INTO planos (nome, duracao_dias, preco) VALUES
                ('mensal', 30, 100.00), ('trimestral', 90, 270.00), ('anual', 365, 960.00)
            """)


def publicar_evento(routing_key, dados):
    # publica no exchange "academia"; o servico de Notificacoes consome
    conexao = pika.BlockingConnection(pika.ConnectionParameters(host=RABBIT_HOST))
    canal = conexao.channel()
    canal.exchange_declare(exchange="academia", exchange_type="topic", durable=True)
    canal.basic_publish(
        exchange="academia",
        routing_key=routing_key,
        body=json.dumps(dados),
        properties=pika.BasicProperties(delivery_mode=2),  # mensagem persistente
    )
    conexao.close()
    print(f"Evento publicado: {routing_key} -> {dados}")


class MatriculasService(matriculas_pb2_grpc.MatriculasServiceServicer):
    def __init__(self, conn):
        self.conn = conn

    def cursor(self):
       # se o postgres reiniciar, a conexao antiga morre; entao testa e reconecta
        try:
            with self.conn.cursor() as teste:
                teste.execute("SELECT 1")
        except psycopg2.Error:
            print("Conexao com o banco caiu, reconectando...")
            self.conn = conectar_banco()
        return self.conn.cursor()

    def CriarPlano(self, request, context):
        if request.duracao_dias <= 0:
            return matriculas_pb2.PlanoResponse(ok=False, mensagem="Duracao invalida")
        if not request.nome.strip():
            return matriculas_pb2.PlanoResponse(ok=False, mensagem="Informe o nome do plano")
        if request.preco < 0:
            return matriculas_pb2.PlanoResponse(ok=False, mensagem="O preco nao pode ser negativo")
        with self.cursor() as cur:
            cur.execute(
                "INSERT INTO planos (nome, duracao_dias, preco) VALUES (%s, %s, %s) RETURNING id",
                (request.nome, request.duracao_dias, request.preco),
            )
            novo_id = cur.fetchone()[0]
        return matriculas_pb2.PlanoResponse(
            ok=True, id=novo_id, nome=request.nome, duracao_dias=request.duracao_dias,
            preco=request.preco, mensagem="Plano criado",
        )

    def ListarPlanos(self, request, context):
        with self.cursor() as cur:
            cur.execute("SELECT id, nome, duracao_dias, preco FROM planos ORDER BY id")
            linhas = cur.fetchall()
        planos = [
            matriculas_pb2.PlanoResponse(ok=True, id=l[0], nome=l[1], duracao_dias=l[2], preco=float(l[3]))
            for l in linhas
        ]
        return matriculas_pb2.ListaPlanos(planos=planos)

    def ExcluirPlano(self, request, context):
        try:
            with self.cursor() as cur:
                cur.execute("DELETE FROM planos WHERE id = %s", (request.id,))
                if cur.rowcount == 0:
                    return matriculas_pb2.PlanoResponse(ok=False, mensagem="Plano nao encontrado")
        except psycopg2.errors.ForeignKeyViolation:
            # o banco nao deixa apagar um plano que ja tem matricula
            return matriculas_pb2.PlanoResponse(ok=False, mensagem="Esse plano ja tem alunos matriculados")
        return matriculas_pb2.PlanoResponse(ok=True, id=request.id, mensagem="Plano excluido")

    def Matricular(self, request, context):
        with self.cursor() as cur:
            cur.execute("SELECT nome, duracao_dias FROM planos WHERE id = %s", (request.plano_id,))
            plano = cur.fetchone()
            if plano is None:
                return matriculas_pb2.MatriculaResponse(ok=False, mensagem="Plano nao encontrado")

            hoje = datetime.date.today()

            # nao deixa matricular de novo enquanto a matricula atual ainda esta ativa
            cur.execute(
                "SELECT MAX(data_vencimento) FROM matriculas WHERE aluno_id = %s", (request.aluno_id,)
            )
            vencimento_atual = cur.fetchone()[0]
            if vencimento_atual is not None and vencimento_atual >= hoje:
                return matriculas_pb2.MatriculaResponse(
                    ok=False, mensagem=f"Voce ja tem uma matricula ativa ate {vencimento_atual.strftime('%d/%m/%Y')}"
                )

            vencimento = hoje + datetime.timedelta(days=plano[1])
            cur.execute(
                """INSERT INTO matriculas (aluno_id, email, plano_id, data_inicio, data_vencimento)
                   VALUES (%s, %s, %s, %s, %s)""",
                (request.aluno_id, request.email, request.plano_id, hoje, vencimento),
            )
        print(f"Aluno {request.aluno_id} matriculado no plano {plano[0]}")
        return matriculas_pb2.MatriculaResponse(
            ok=True, status="ativa", plano=plano[0], vencimento=str(vencimento),
            mensagem="Matricula realizada",
        )

    def VerificarStatus(self, request, context):
        # pega a matricula mais recente do aluno
        with self.cursor() as cur:
            cur.execute(
                """SELECT p.nome, m.data_vencimento FROM matriculas m
                   JOIN planos p ON p.id = m.plano_id
                   WHERE m.aluno_id = %s ORDER BY m.id DESC LIMIT 1""",
                (request.aluno_id,),
            )
            linha = cur.fetchone()

        if linha is None:
            return matriculas_pb2.MatriculaResponse(ok=True, status="sem_matricula", mensagem="Aluno sem matricula")

        status = "ativa" if linha[1] >= datetime.date.today() else "vencida"
        return matriculas_pb2.MatriculaResponse(
            ok=True, status=status, plano=linha[0], vencimento=str(linha[1]),
        )


def rotina_vencimento():
    # roda em uma thread separada, procurando planos perto de vencer
    while True:
        try:
            # abre uma conexao nova a cada rodada, assim se o banco reiniciar a rotina continua 
            conn = conectar_banco()
            hoje = datetime.date.today()
            limite = hoje + datetime.timedelta(days=DIAS_AVISO)
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT m.id, m.aluno_id, m.email, p.nome, m.data_vencimento FROM matriculas m
                       JOIN planos p ON p.id = m.plano_id
                       WHERE m.avisado = FALSE AND m.data_vencimento BETWEEN %s AND %s""",
                    (hoje, limite),
                )
                for mat_id, aluno_id, email, plano, venc in cur.fetchall():
                    publicar_evento("plano.vencendo", {
                        "aluno_id": aluno_id, "email": email,
                        "plano": plano, "vencimento": str(venc),
                    })
                    cur.execute("UPDATE matriculas SET avisado = TRUE WHERE id = %s", (mat_id,))
            conn.close()
        except Exception as erro:
            print("Erro na rotina de vencimento:", erro)
        time.sleep(INTERVALO_ROTINA)


def main():
    conn = conectar_banco()
    criar_tabelas(conn)

    threading.Thread(target=rotina_vencimento, daemon=True).start()

    servidor = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    matriculas_pb2_grpc.add_MatriculasServiceServicer_to_server(MatriculasService(conn), servidor)
    servidor.add_insecure_port(f"[::]:{PORTA}")
    servidor.start()
    print(f"Servico de Matriculas rodando na porta {PORTA}")
    servidor.wait_for_termination()


if __name__ == "__main__":
    main()

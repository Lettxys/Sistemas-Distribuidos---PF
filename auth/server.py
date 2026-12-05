# Servico de Autenticacao
# Cadastro, login e validacao de token JWT (via gRPC)
import os
import time
import datetime
from concurrent import futures

import bcrypt
import grpc
import jwt
import psycopg2

import auth_pb2
import auth_pb2_grpc

DB_URL = os.getenv("DB_URL", "postgresql://postgres:postgres@localhost:5432/auth_db")
JWT_SECRET = os.getenv("JWT_SECRET", "segredo-da-academia")
PORTA = os.getenv("PORTA", "50051")
RECEPCAO_EMAIL = os.getenv("RECEPCAO_EMAIL", "recepcao@academia.com")
RECEPCAO_SENHA = os.getenv("RECEPCAO_SENHA", "recepcao123")


def conectar_banco():
    # tenta varias vezes porque o postgres pode demorar pra subir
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
            CREATE TABLE IF NOT EXISTS usuarios (
                id SERIAL PRIMARY KEY,
                nome VARCHAR(100) NOT NULL,
                email VARCHAR(100) UNIQUE NOT NULL,
                senha_hash VARCHAR(200) NOT NULL,
                perfil VARCHAR(20) NOT NULL
            )
        """)


def criar_conta_recepcao(conn):
    # cria a conta da recepcao (se ainda nao existir) com os dados do docker-compose
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM usuarios WHERE email = %s", (RECEPCAO_EMAIL,))
        if cur.fetchone() is None:
            senha_hash = bcrypt.hashpw(RECEPCAO_SENHA.encode(), bcrypt.gensalt()).decode()
            cur.execute(
                "INSERT INTO usuarios (nome, email, senha_hash, perfil) VALUES (%s, %s, %s, 'recepcao')",
                ("Recepcao", RECEPCAO_EMAIL, senha_hash),
            )
            print(f"Conta da recepcao criada: {RECEPCAO_EMAIL}")


class AuthService(auth_pb2_grpc.AuthServiceServicer):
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

    def Cadastrar(self, request, context):
        # pelo cadastro publico so da pra criar aluno;
        # a conta da recepcao e criada automaticamente quando o servico sobe
        if request.perfil != "aluno":
            return auth_pb2.UsuarioResponse(ok=False, mensagem="Pelo cadastro so e possivel criar conta de aluno")
        if not request.email or not request.senha:
            return auth_pb2.UsuarioResponse(ok=False, mensagem="Email e senha sao obrigatorios")

        # senha guardada com hash (bcrypt), nunca em texto puro
        senha_hash = bcrypt.hashpw(request.senha.encode(), bcrypt.gensalt()).decode()
        try:
            with self.cursor() as cur:
                cur.execute(
                    "INSERT INTO usuarios (nome, email, senha_hash, perfil) VALUES (%s, %s, %s, %s) RETURNING id",
                    (request.nome, request.email, senha_hash, request.perfil),
                )
                novo_id = cur.fetchone()[0]
        except psycopg2.errors.UniqueViolation:
            return auth_pb2.UsuarioResponse(ok=False, mensagem="Email ja cadastrado")

        print(f"Usuario cadastrado: {request.email} ({request.perfil})")
        return auth_pb2.UsuarioResponse(
            ok=True, id=novo_id, nome=request.nome, email=request.email,
            perfil=request.perfil, mensagem="Cadastro realizado",
        )

    def Login(self, request, context):
        with self.cursor() as cur:
            cur.execute("SELECT id, nome, senha_hash, perfil FROM usuarios WHERE email = %s", (request.email,))
            usuario = cur.fetchone()

        if usuario is None or not bcrypt.checkpw(request.senha.encode(), usuario[2].encode()):
            return auth_pb2.LoginResponse(ok=False, mensagem="Email ou senha incorretos")

        payload = {
            "id": usuario[0],
            "nome": usuario[1],
            "email": request.email,
            "perfil": usuario[3],
            "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=8),
        }
        token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
        print(f"Login feito: {request.email}")
        return auth_pb2.LoginResponse(ok=True, token=token, mensagem="Login realizado")

    def ValidarToken(self, request, context):
        try:
            dados = jwt.decode(request.token, JWT_SECRET, algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            return auth_pb2.UsuarioResponse(ok=False, mensagem="Token expirado")
        except jwt.InvalidTokenError:
            return auth_pb2.UsuarioResponse(ok=False, mensagem="Token invalido")

        return auth_pb2.UsuarioResponse(
            ok=True, id=dados["id"], nome=dados["nome"],
            email=dados["email"], perfil=dados["perfil"],
        )


def main():
    conn = conectar_banco()
    criar_tabelas(conn)
    criar_conta_recepcao(conn)

    servidor = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    auth_pb2_grpc.add_AuthServiceServicer_to_server(AuthService(conn), servidor)
    servidor.add_insecure_port(f"[::]:{PORTA}")
    servidor.start()
    print(f"Servico de Autenticacao rodando na porta {PORTA}")
    servidor.wait_for_termination()


if __name__ == "__main__":
    main()

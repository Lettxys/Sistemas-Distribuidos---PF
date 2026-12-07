# API Gateway
# Unico ponto de entrada do sistema. Recebe chamadas HTTP/REST do frontend,
# valida o token com o servico de Autenticacao, confere o perfil do usuario
# e repassa a chamada para o microsservico certo usando gRPC.
import os

import grpc
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import auth_pb2, auth_pb2_grpc
import matriculas_pb2, matriculas_pb2_grpc
import aulas_pb2, aulas_pb2_grpc
import checkin_pb2, checkin_pb2_grpc

# enderecos dos servicos (nomes do docker-compose)
auth = auth_pb2_grpc.AuthServiceStub(grpc.insecure_channel(os.getenv("AUTH_ADDR", "localhost:50051")))
matriculas = matriculas_pb2_grpc.MatriculasServiceStub(grpc.insecure_channel(os.getenv("MATRICULAS_ADDR", "localhost:50052")))
aulas = aulas_pb2_grpc.AulasServiceStub(grpc.insecure_channel(os.getenv("AULAS_ADDR", "localhost:50053")))
checkin = checkin_pb2_grpc.CheckinServiceStub(grpc.insecure_channel(os.getenv("CHECKIN_ADDR", "localhost:50054")))

app = FastAPI(title="API Gateway - Academia")

# libera o frontend (que roda em outra porta) a chamar a API
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---------- modelos do corpo das requisicoes ----------
class Cadastro(BaseModel):
    nome: str
    email: str
    senha: str

class Login(BaseModel):
    email: str
    senha: str

class Plano(BaseModel):
    nome: str
    duracao_dias: int
    preco: float

class Matricula(BaseModel):
    plano_id: int

class Aula(BaseModel):
    nome: str
    horario: str
    vagas: int


# ---------- funcao que valida o token e o perfil ----------
def usuario_logado(authorization, perfil_necessario=None):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Token nao enviado")
    token = authorization.replace("Bearer ", "")

    usuario = auth.ValidarToken(auth_pb2.TokenRequest(token=token))
    if not usuario.ok:
        raise HTTPException(status_code=401, detail=usuario.mensagem)
    if perfil_necessario and usuario.perfil != perfil_necessario:
        raise HTTPException(status_code=403, detail="Sem permissao para esta acao")
    return usuario


def checar(resposta):
    # se o servico respondeu ok=False, devolve erro 400 com a mensagem
    if not resposta.ok:
        raise HTTPException(status_code=400, detail=resposta.mensagem)


# ---------- rotas publicas ----------
@app.post("/cadastro")
def cadastrar(dados: Cadastro):
    # o cadastro publico sempre cria aluno; a conta da recepcao ja vem pronta
    r = auth.Cadastrar(auth_pb2.CadastroRequest(**dados.model_dump(), perfil="aluno"))
    checar(r)
    return {"id": r.id, "nome": r.nome, "email": r.email, "perfil": r.perfil}

@app.post("/login")
def login(dados: Login):
    r = auth.Login(auth_pb2.LoginRequest(**dados.model_dump()))
    checar(r)
    return {"token": r.token}


# ---------- rotas de qualquer usuario logado ----------
@app.get("/me")
def me(authorization: str = Header(None)):
    u = usuario_logado(authorization)
    return {"id": u.id, "nome": u.nome, "email": u.email, "perfil": u.perfil}

@app.get("/planos")
def listar_planos(authorization: str = Header(None)):
    usuario_logado(authorization)
    r = matriculas.ListarPlanos(matriculas_pb2.Vazio())
    return [{"id": p.id, "nome": p.nome, "duracao_dias": p.duracao_dias, "preco": p.preco} for p in r.planos]

@app.get("/aulas")
def listar_aulas(authorization: str = Header(None)):
    usuario_logado(authorization)
    r = aulas.ListarAulas(aulas_pb2.Vazio())
    return [{"id": a.id, "nome": a.nome, "horario": a.horario, "vagas": a.vagas} for a in r.aulas]


# ---------- rotas do aluno ----------
@app.post("/matriculas")
def matricular(dados: Matricula, authorization: str = Header(None)):
    u = usuario_logado(authorization, "aluno")
    r = matriculas.Matricular(matriculas_pb2.MatriculaRequest(aluno_id=u.id, email=u.email, plano_id=dados.plano_id))
    checar(r)
    return {"status": r.status, "plano": r.plano, "vencimento": r.vencimento}

@app.get("/matriculas/minha")
def minha_matricula(authorization: str = Header(None)):
    u = usuario_logado(authorization, "aluno")
    r = matriculas.VerificarStatus(matriculas_pb2.AlunoRequest(aluno_id=u.id))
    return {"status": r.status, "plano": r.plano, "vencimento": r.vencimento}

@app.get("/aulas/minhas")
def minhas_aulas(authorization: str = Header(None)):
    u = usuario_logado(authorization, "aluno")
    r = aulas.ListarReservas(aulas_pb2.AlunoRequest(aluno_id=u.id))
    return [{"id": a.id, "nome": a.nome, "horario": a.horario} for a in r.aulas]

@app.post("/aulas/{aula_id}/reservar")
def reservar(aula_id: int, authorization: str = Header(None)):
    u = usuario_logado(authorization, "aluno")

    # so deixa reservar quem tem matricula ativa
    m = matriculas.VerificarStatus(matriculas_pb2.AlunoRequest(aluno_id=u.id))
    if m.status == "sem_matricula":
        raise HTTPException(status_code=403, detail="Você precisa de uma matrícula ativa para reservar aulas")
    if m.status == "vencida":
        raise HTTPException(status_code=403, detail=f"Sua matrícula está vencida desde {m.vencimento}")

    r = aulas.Reservar(aulas_pb2.ReservaRequest(aula_id=aula_id, aluno_id=u.id, email=u.email))
    checar(r)
    return {"mensagem": r.mensagem}

@app.post("/checkin")
def fazer_checkin(authorization: str = Header(None)):
    u = usuario_logado(authorization, "aluno")
    r = checkin.FazerCheckin(checkin_pb2.CheckinRequest(aluno_id=u.id))
    checar(r)
    return {"mensagem": r.mensagem, "data_hora": r.data_hora}


# ---------- rotas da recepcao ----------
@app.post("/planos")
def criar_plano(dados: Plano, authorization: str = Header(None)):
    usuario_logado(authorization, "recepcao")
    r = matriculas.CriarPlano(matriculas_pb2.PlanoRequest(**dados.model_dump()))
    checar(r)
    return {"id": r.id, "nome": r.nome}

@app.post("/aulas")
def criar_aula(dados: Aula, authorization: str = Header(None)):
    usuario_logado(authorization, "recepcao")
    r = aulas.CriarAula(aulas_pb2.AulaRequest(**dados.model_dump()))
    checar(r)
    return {"id": r.id, "nome": r.nome}


@app.delete("/planos/{plano_id}")
def excluir_plano(plano_id: int, authorization: str = Header(None)):
    usuario_logado(authorization, "recepcao")
    r = matriculas.ExcluirPlano(matriculas_pb2.PlanoIdRequest(id=plano_id))
    checar(r)
    return {"mensagem": r.mensagem}

@app.delete("/aulas/{aula_id}")
def excluir_aula(aula_id: int, authorization: str = Header(None)):
    usuario_logado(authorization, "recepcao")
    r = aulas.ExcluirAula(aulas_pb2.AulaIdRequest(id=aula_id))
    checar(r)
    return {"mensagem": r.mensagem}


# se algum microsservico estiver fora do ar, responde 503 em vez de quebrar
@app.exception_handler(grpc.RpcError)
def servico_fora(request, erro):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=503, content={"detail": "Servico indisponivel no momento"})

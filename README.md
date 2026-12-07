# Sistema de Gestão de Academia — Sistemas Distribuídos

Projeto final da disciplina de Sistemas Distribuídos (UFC - Campus Crateús).

Sistema de academia feito com **microsserviços**. O aluno se cadastra, escolhe um plano,
reserva vaga em aulas coletivas e faz check-in. A recepção cadastra planos e aulas.

## Equipe

| Integrante | Responsabilidade |
|---|---|
| Leticia Almeida Lima | Estrutura do projeto, contratos gRPC (`proto/`), serviço de Autenticação e API Gateway |
| Antônia Franciane Ferreira Ximenes | Serviço de Aulas (reservas com controle de vagas) e documentação |
| Antônio Ruan Henrique Gomes | Serviços de Matrículas e Check-in, rotina de vencimento e Docker Compose |
| Alisson Farias Aragão Moreira | Serviço de Notificações (RabbitMQ + e-mail) e Frontend |

## Arquitetura

![Arquitetura do sistema](docs/arquitetura.png)

> O arquivo editável do diagrama está em [`docs/arquitetura.drawio`](docs/arquitetura.drawio) (abre no https://app.diagrams.net).

Cada serviço tem seu próprio banco no PostgreSQL (`auth_db`, `matriculas_db`, `aulas_db`, `checkin_db`).

### Tecnologias de comunicação usadas

| De → Para | Tecnologia |
|---|---|
| Frontend → Gateway | HTTP/REST |
| Gateway → Autenticação, Matrículas, Aulas, Check-in | gRPC |
| Check-in → Matrículas (matrícula ativa?) | gRPC |
| Aulas / Matrículas → Notificações | RabbitMQ (AMQP) |
| Notificações → MailHog | SMTP |
| Cada serviço → seu banco | SQL (PostgreSQL) |

### Eventos no RabbitMQ

| Evento | Quem publica | Quando |
|---|---|---|
| `reserva.confirmada` | Aulas | quando uma reserva dá certo |
| `plano.vencendo` | Matrículas | rotina que roda a cada 30s e acha planos que vencem em até 3 dias |

A fila `notificacoes` é durável: se o serviço de Notificações cair, as mensagens ficam
guardadas e são entregues quando ele voltar.

## Como rodar

Precisa ter o **Docker** (com Docker Compose) instalado.

```bash
docker compose up --build
```

Depois é só abrir:

| O quê | Endereço |
|---|---|
| Frontend | http://localhost:8080 |
| API Gateway (documentação automática) | http://localhost:8000/docs |
| E-mails enviados (MailHog) | http://localhost:8025 |
| Painel do RabbitMQ (guest / guest) | http://localhost:15672 |

Para parar: `docker compose down` (ou `docker compose down -v` para apagar o banco também).

### Conta da recepção

O cadastro pela tela inicial cria **apenas alunos**. A conta da recepção é criada automaticamente
quando o serviço de Autenticação sobe (os dados ficam no `docker-compose.yml`):

| E-mail | Senha |
|---|---|
| `recepcao@academia.com` | `recepcao123` |

## Roteiro para testar

1. Entre com a conta da **recepção** (veja acima) e cadastre uma aula (ex: spinning, com 2 vagas). Saia.
2. Crie uma conta de **aluno** pela tela inicial e entre.
3. Repare que o cadastro não tem opção de recepção: pela tela inicial só dá para criar aluno.
4. Tente fazer check-in ou reservar uma aula → **negado** (sem matrícula).
5. Escolha um plano → matrícula ativa (tentar escolher outro plano agora é bloqueado). Faça check-in → **liberado**.
6. Reserve a aula → o e-mail de confirmação aparece no MailHog.
7. Com outros alunos, reserve até acabar as vagas → a aula some da lista e a reserva é bloqueada.
8. Para ver o aviso de vencimento: na recepção crie um plano com 2 dias, matricule um aluno novo (sem matrícula) nele
   e espere ~30 segundos → chega o e-mail "Seu plano está perto de vencer".

## Estrutura de pastas

```
proto/          contratos gRPC (.proto)
auth/           serviço de Autenticação (cadastro, login, JWT)
matriculas/     serviço de Matrículas (planos, matrícula, rotina de vencimento)
aulas/          serviço de Aulas (aulas e reservas)
checkin/        serviço de Check-in
notificacoes/   consumidor do RabbitMQ que envia os e-mails
gateway/        API Gateway (REST -> gRPC)
frontend/       interface web
db/             script que cria os bancos no PostgreSQL
docs/           diagrama da arquitetura (PNG e .drawio)
docker-compose.yml
```

## Tecnologias

- Python 3.11
- gRPC (`grpcio`, `grpcio-tools`)
- FastAPI + Uvicorn (API Gateway)
- RabbitMQ (`pika`)
- PostgreSQL (`psycopg2`)
- JWT (`PyJWT`) e `bcrypt` para as senhas
- HTML, CSS e JavaScript puro no frontend (servido pelo Nginx)
- MailHog (servidor SMTP de teste)
- Docker e Docker Compose

# Servico de Notificacoes
# Fica escutando a fila do RabbitMQ e envia os e-mails para o aluno.
# Os e-mails vao para o MailHog (servidor SMTP de teste), que mostra
# tudo numa pagina web: http://localhost:8025
import os
import json
import time
import smtplib
from email.mime.text import MIMEText

import pika

RABBIT_HOST = os.getenv("RABBIT_HOST", "localhost")
SMTP_HOST = os.getenv("SMTP_HOST", "localhost")
SMTP_PORT = int(os.getenv("SMTP_PORT", "1025"))
REMETENTE = "academia@academia.com"
FILA = "notificacoes"


def enviar_email(para, assunto, texto):
    msg = MIMEText(texto, "plain", "utf-8")
    msg["Subject"] = assunto
    msg["From"] = REMETENTE
    msg["To"] = para
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as smtp:
        smtp.send_message(msg)
    print(f"E-mail enviado para {para}: {assunto}")


def montar_email(evento, dados):
    if evento == "reserva.confirmada":
        assunto = "Reserva confirmada!"
        texto = f"Ola! Sua vaga na aula de {dados['aula']} ({dados['horario']}) esta garantida."
    elif evento == "plano.vencendo":
        assunto = "Seu plano esta perto de vencer"
        texto = f"Ola! Seu plano {dados['plano']} vence em {dados['vencimento']}. Renove para continuar treinando."
    else:
        return None, None
    return assunto, texto


def ao_receber(canal, metodo, propriedades, corpo):
    evento = metodo.routing_key
    dados = json.loads(corpo)
    print(f"Evento recebido: {evento} -> {dados}")

    assunto, texto = montar_email(evento, dados)
    if assunto is None:
        canal.basic_ack(delivery_tag=metodo.delivery_tag)
        return

    try:
        enviar_email(dados["email"], assunto, texto)
        # so confirma (ack) depois de enviar; se der erro a mensagem volta pra fila
        canal.basic_ack(delivery_tag=metodo.delivery_tag)
    except Exception as erro:
        print("Erro ao enviar e-mail, devolvendo pra fila:", erro)
        time.sleep(3)
        canal.basic_nack(delivery_tag=metodo.delivery_tag, requeue=True)


def conectar_rabbit():
    for tentativa in range(30):
        try:
            return pika.BlockingConnection(pika.ConnectionParameters(host=RABBIT_HOST))
        except pika.exceptions.AMQPConnectionError:
            print("RabbitMQ ainda nao esta pronto, tentando de novo...")
            time.sleep(2)
    raise Exception("Nao foi possivel conectar no RabbitMQ")


def main():
    conexao = conectar_rabbit()
    canal = conexao.channel()

    # fila duravel: se este servico cair, as mensagens continuam guardadas
    canal.exchange_declare(exchange="academia", exchange_type="topic", durable=True)
    canal.queue_declare(queue=FILA, durable=True)
    canal.queue_bind(queue=FILA, exchange="academia", routing_key="reserva.confirmada")
    canal.queue_bind(queue=FILA, exchange="academia", routing_key="plano.vencendo")

    canal.basic_qos(prefetch_count=1)
    canal.basic_consume(queue=FILA, on_message_callback=ao_receber)
    print("Servico de Notificacoes aguardando mensagens...")
    canal.start_consuming()


if __name__ == "__main__":
    main()

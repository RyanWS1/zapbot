"""API HTTP em FastAPI para webhook de mensagens, agendamentos e retorno de clientes."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from zapbot.core import (
    agendar_horario,
    enviar_mensagem_whatsapp,
    gerar_resposta_automatica,
    inicializar_banco,
    listar_agendamentos,
    listar_clientes_para_retorno,
    registrar_ou_atualizar_cliente,
)

load_dotenv()
DB_PATH = Path(os.getenv("ZAP_DB_PATH", "data/clientes.db"))
DIAS_RETORNO = int(os.getenv("DIAS_INATIVIDADE_RETORNO", "30"))

app = FastAPI(title="ZapBot MEI", version="0.1.0")


@app.on_event("startup")
def _startup() -> None:
    inicializar_banco(DB_PATH)


class WebhookMensagem(BaseModel):
    telefone: str
    mensagem: str
    nome: str | None = None


class NovoAgendamento(BaseModel):
    telefone: str
    servico: str
    data_hora: str
    nome: str | None = None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/webhook/mensagem")
def receber_mensagem(payload: WebhookMensagem) -> dict:
    """Recebe mensagem do gateway WhatsApp, registra cliente e responde automaticamente."""
    registrar_ou_atualizar_cliente(DB_PATH, payload.telefone, nome=payload.nome)
    resposta = gerar_resposta_automatica(payload.mensagem)
    envio = enviar_mensagem_whatsapp(DB_PATH, payload.telefone, resposta, tipo="resposta_auto")
    return {"resposta": resposta, "envio": envio}


@app.get("/agendamentos")
def get_agendamentos() -> list[dict]:
    return listar_agendamentos(DB_PATH)


@app.post("/agendamentos", status_code=201)
def criar_agendamento(payload: NovoAgendamento) -> dict:
    try:
        ag_id = agendar_horario(
            DB_PATH,
            telefone=payload.telefone,
            servico=payload.servico,
            data_hora=payload.data_hora,
            nome=payload.nome,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"id": ag_id, "status": "confirmado"}


@app.post("/retorno/disparar")
def disparar_retorno(dias: int = DIAS_RETORNO) -> dict:
    """Envia lembrete amigável para clientes sem atendimento recente."""
    clientes = listar_clientes_para_retorno(DB_PATH, dias_inatividade=dias)
    enviados = []
    for cli in clientes:
        nome = cli["nome"] or "tudo bem"
        msg = (
            f"Oi, {nome}! Já faz um tempinho desde seu último atendimento por aqui. "
            "Se precisar agendar um novo horário nesta semana, é só responder esta mensagem."
        )
        enviados.append(enviar_mensagem_whatsapp(DB_PATH, cli["telefone"], msg, tipo="retorno"))
    return {"total": len(enviados), "detalhes": enviados}

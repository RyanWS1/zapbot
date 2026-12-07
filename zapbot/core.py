"""Regras de negócio do ZapBot: respostas automáticas, agendamentos e retorno de clientes."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sqlite3
from typing import Iterator

import httpx

from zapbot.utils import limpar_texto, normalizar_telefone

# Respostas padrão por palavra-chave para atendimento inicial do MEI
REGRAS_PADRAO: dict[tuple[str, ...], str] = {
    ("horario", "horário", "agenda", "agendar", "marcar"): (
        "Para agendar um horário, envie o serviço desejado, dia e período (manhã/tarde)."
    ),
    ("preco", "preço", "valor", "orcamento", "orçamento"): (
        "Os valores variam conforme o serviço. Me diga qual serviço você procura para eu te passar certinho."
    ),
    ("endereco", "endereço", "onde fica", "localizacao", "localização"): (
        "Estamos atendendo com horário marcado. Assim que confirmar o horário, envio a localização."
    ),
}


def _agora_utc() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def conectar(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Abre conexão SQLite garantindo commit e fechamento no Windows/Linux."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def inicializar_banco(db_path: Path) -> None:
    """Cria tabelas de clientes, agendamentos e histórico de disparos."""
    with conectar(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS clientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telefone TEXT NOT NULL UNIQUE,
                nome TEXT,
                ultimo_atendimento TEXT,
                opt_out INTEGER NOT NULL DEFAULT 0,
                criado_em TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS agendamentos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cliente_id INTEGER NOT NULL,
                servico TEXT NOT NULL,
                data_hora TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL DEFAULT 'confirmado',
                criado_em TEXT NOT NULL,
                FOREIGN KEY (cliente_id) REFERENCES clientes(id)
            );

            CREATE TABLE IF NOT EXISTS log_envios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telefone TEXT NOT NULL,
                tipo TEXT NOT NULL,
                mensagem TEXT NOT NULL,
                status TEXT NOT NULL,
                enviado_em TEXT NOT NULL
            );
            """
        )


def registrar_ou_atualizar_cliente(
    db_path: Path,
    telefone: str,
    nome: str | None = None,
    ultimo_atendimento: str | None = None,
) -> int:
    """Garante que o cliente exista no banco e retorna seu ID."""
    tel_norm = normalizar_telefone(telefone)
    if not tel_norm:
        raise ValueError("Telefone inválido.")

    agora = _agora_utc().isoformat(timespec="seconds")
    with conectar(db_path) as conn:
        row = conn.execute(
            "SELECT id FROM clientes WHERE telefone = ?",
            (tel_norm,),
        ).fetchone()

        if row is None:
            cur = conn.execute(
                """
                INSERT INTO clientes (telefone, nome, ultimo_atendimento, criado_em)
                VALUES (?, ?, ?, ?)
                """,
                (tel_norm, nome, ultimo_atendimento or agora, agora),
            )
            return int(cur.lastrowid)

        if nome is not None or ultimo_atendimento is not None:
            conn.execute(
                """
                UPDATE clientes
                SET nome = COALESCE(?, nome),
                    ultimo_atendimento = COALESCE(?, ultimo_atendimento)
                WHERE id = ?
                """,
                (nome, ultimo_atendimento, row["id"]),
            )
        return int(row["id"])


def gerar_resposta_automatica(texto_recebido: str) -> str:
    """Escolhe uma resposta automática simples com base nas palavras-chave."""
    texto = limpar_texto(texto_recebido)
    for palavras, resposta in REGRAS_PADRAO.items():
        if any(p in texto for p in palavras):
            return resposta
    return "Olá! Recebi sua mensagem. Em instantes retorno por aqui, ou digite 'agendar' para ver horários."


def agendar_horario(
    db_path: Path,
    telefone: str,
    servico: str,
    data_hora: str,
    nome: str | None = None,
) -> int:
    """Agenda um horário validando conflito no mesmo slot."""
    cliente_id = registrar_ou_atualizar_cliente(db_path, telefone, nome=nome)
    agora = _agora_utc().isoformat(timespec="seconds")

    with conectar(db_path) as conn:
        ocupado = conn.execute(
            "SELECT id FROM agendamentos WHERE data_hora = ? AND status = 'confirmado'",
            (data_hora.strip(),),
        ).fetchone()
        if ocupado is not None:
            raise ValueError(f"Horário {data_hora} já está reservado.")

        cur = conn.execute(
            """
            INSERT INTO agendamentos (cliente_id, servico, data_hora, criado_em)
            VALUES (?, ?, ?, ?)
            """,
            (cliente_id, servico.strip(), data_hora.strip(), agora),
        )
        return int(cur.lastrowid)


def listar_agendamentos(db_path: Path) -> list[dict]:
    """Lista todos os agendamentos confirmados em ordem cronológica."""
    with conectar(db_path) as conn:
        rows = conn.execute(
            """
            SELECT a.id, c.telefone, c.nome, a.servico, a.data_hora, a.status
            FROM agendamentos a
            JOIN clientes c ON c.id = a.cliente_id
            ORDER BY a.data_hora ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def listar_clientes_para_retorno(db_path: Path, dias_inatividade: int = 30) -> list[dict]:
    """Retorna clientes ativos cujo último atendimento passou do limite de dias."""
    corte = (_agora_utc() - timedelta(days=dias_inatividade)).isoformat(timespec="seconds")
    with conectar(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, telefone, nome, ultimo_atendimento
            FROM clientes
            WHERE opt_out = 0 AND ultimo_atendimento IS NOT NULL AND ultimo_atendimento <= ?
            ORDER BY ultimo_atendimento ASC
            """,
            (corte,),
        ).fetchall()
        return [dict(r) for r in rows]


def enviar_mensagem_whatsapp(db_path: Path, telefone: str, mensagem: str, tipo: str = "auto") -> dict:
    """Envia mensagem via API configurada no .env ou simula em modo dry-run."""
    tel_norm = normalizar_telefone(telefone)
    api_url = os.getenv("ZAP_API_URL", "").rstrip("/")
    api_key = os.getenv("ZAP_API_KEY", "").strip()
    instancia = os.getenv("ZAP_INSTANCIA", "mei_principal")
    agora = _agora_utc().isoformat(timespec="seconds")

    # Sem chave configurada, não falha — apenas registra como simulação local
    if not api_url or not api_key:
        status = "dry_run"
    else:
        endpoint = f"{api_url}/message/sendText/{instancia}"
        headers = {"apikey": api_key, "Content-Type": "application/json"}
        payload = {"number": tel_norm, "text": mensagem}
        try:
            resp = httpx.post(endpoint, json=payload, headers=headers, timeout=10.0)
            status = "enviado" if resp.status_code < 400 else f"erro_{resp.status_code}"
        except httpx.HTTPError:
            status = "erro_rede"

    with conectar(db_path) as conn:
        conn.execute(
            """
            INSERT INTO log_envios (telefone, tipo, mensagem, status, enviado_em)
            VALUES (?, ?, ?, ?, ?)
            """,
            (tel_norm, tipo, mensagem, status, agora),
        )
    return {"telefone": tel_norm, "status": status, "mensagem": mensagem}

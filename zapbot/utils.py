"""Funções utilitárias de higienização de telefone e texto."""

from __future__ import annotations

from datetime import datetime
import re


def normalizar_telefone(telefone: str) -> str:
    """Remove caracteres não numéricos e garante DDI 55 quando vier apenas DDD+número."""
    digitos = re.sub(r"\D", "", telefone or "")
    if len(digitos) in (10, 11):
        return f"55{digitos}"
    return digitos


def limpar_texto(texto: str) -> str:
    """Normaliza espaços e coloca em minúsculas para bater palavras-chave."""
    return " ".join((texto or "").strip().lower().split())


def saudacao_por_horario(hora: int | None = None) -> str:
    """Retorna saudação adequada ao horário do dia."""
    h = datetime.now().hour if hora is None else hora
    if 5 <= h < 12:
        return "Bom dia"
    if 12 <= h < 18:
        return "Boa tarde"
    return "Boa noite"

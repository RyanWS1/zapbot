"""Testes unitários offline para o ZapBot MEI."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from zapbot.core import (
    agendar_horario,
    gerar_resposta_automatica,
    inicializar_banco,
    listar_agendamentos,
    listar_clientes_para_retorno,
    registrar_ou_atualizar_cliente,
)
from zapbot.utils import normalizar_telefone


class TestZapBot(unittest.TestCase):
    def test_normalizar_telefone_br(self) -> None:
        self.assertEqual(normalizar_telefone("(55) 99999-1234"), "5555999991234")
        self.assertEqual(normalizar_telefone("+55 11 98888-7777"), "5511988887777")

    def test_resposta_automatica(self) -> None:
        resp = gerar_resposta_automatica("Oi, quero saber o PREÇO do serviço")
        self.assertIn("valores", resp.lower())

    def test_agendamento_e_conflito(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "zap.db"
            inicializar_banco(db)
            agendar_horario(db, "55999991111", "Corte", "2026-12-10 14:00", nome="Ana")
            self.assertEqual(len(listar_agendamentos(db)), 1)
            with self.assertRaises(ValueError):
                agendar_horario(db, "55999992222", "Barba", "2026-12-10 14:00")

    def test_clientes_para_retorno(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "zap.db"
            inicializar_banco(db)
            antigo = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat(timespec="seconds")
            registrar_ou_atualizar_cliente(db, "55999993333", nome="Carlos", ultimo_atendimento=antigo)
            pendentes = listar_clientes_para_retorno(db, dias_inatividade=30)
            self.assertEqual(len(pendentes), 1)
            self.assertEqual(pendentes[0]["nome"], "Carlos")


if __name__ == "__main__":
    unittest.main()

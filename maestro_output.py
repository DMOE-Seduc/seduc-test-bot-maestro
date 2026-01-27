#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MaestroOutputManager - Gerenciador de Outputs de Negocio
========================================================
Classe para separar logs tecnicos de dados estruturados para dashboards.

Uso:
    output_manager = MaestroOutputManager(
        api_url=config.api_url,
        token=config.api_token,
        execution_id=config.execution_id,
        fallback_dir=config.output_dir
    )

    with output_manager:
        output_manager.registrar(
            item_type="pdf",
            status="sucesso",
            item_id="2024/001234",
            payload={"paginas": 5},
            valor=1500.00
        )
"""

import json
import time
from datetime import datetime, UTC
from pathlib import Path
from typing import Any

import httpx


class MaestroOutputManager:
    """
    Gerenciador de outputs de negocio para bots Maestro.

    Diferente dos logs tecnicos (StructuredLogger), esta classe
    registra dados estruturados para dashboards e relatorios.

    Features:
    - Auto-flush a cada 50 itens
    - Retry (3 tentativas) em caso de falha de API
    - Fallback para arquivo local se API indisponivel
    - Context manager (with statement)
    """

    BATCH_SIZE = 50
    MAX_RETRIES = 3
    API_TIMEOUT = 30
    MAX_MESSAGE_LENGTH = 500

    def __init__(
        self,
        api_url: str,
        token: str,
        execution_id: str,
        fallback_dir: Path | str | None = None
    ):
        """
        Inicializa o gerenciador de outputs.

        Args:
            api_url: URL base da API do Maestro
            token: Token JWT para autenticacao
            execution_id: ID da execucao atual
            fallback_dir: Diretorio para fallback se API indisponivel
        """
        self.api_url = api_url.rstrip("/")
        self.execution_id = execution_id
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.fallback_dir = Path(fallback_dir) if fallback_dir else Path("./output")

        self._buffer: list[dict[str, Any]] = []
        self._stats = {"sucesso": 0, "erro": 0, "ignorado": 0, "parcial": 0}
        self._total_sent = 0
        self._total_failed = 0

    def registrar(
        self,
        item_type: str,
        status: str = "sucesso",
        item_id: str | None = None,
        mensagem: str | None = None,
        payload: dict[str, Any] | None = None,
        valor: float | None = None
    ) -> None:
        """
        Registra um item processado.

        Args:
            item_type: Tipo do item ("site", "produto", "link", etc)
            status: "sucesso", "erro", "ignorado", "parcial"
            item_id: Identificador externo do item
            mensagem: Mensagem descritiva curta (max 500 chars)
            payload: Dados especificos em dict (sera salvo como JSON)
            valor: Valor numerico para agregacoes (soma, media)

        Exemplo:
            output_manager.registrar(
                item_type="site",
                status="sucesso",
                item_id="SauceDemo",
                payload={"url": "https://...", "items": 10},
                valor=10.0
            )
        """
        # Trunca mensagem se necessario
        if mensagem and len(mensagem) > self.MAX_MESSAGE_LENGTH:
            mensagem = mensagem[:self.MAX_MESSAGE_LENGTH]

        output = {
            "item_type": item_type,
            "status": status,
            "item_id": item_id,
            "mensagem": mensagem,
            "payload": payload,
            "valor_numerico": valor,
            "registered_at": datetime.now(UTC).isoformat().replace("+00:00", "Z")
        }

        self._buffer.append(output)
        self._stats[status] = self._stats.get(status, 0) + 1

        # Auto-flush a cada BATCH_SIZE itens
        if len(self._buffer) >= self.BATCH_SIZE:
            self.flush()

    def flush(self) -> bool:
        """
        Envia buffer para a API com retry.

        Returns:
            True se enviou com sucesso, False se usou fallback
        """
        if not self._buffer:
            return True

        buffer_to_send = self._buffer.copy()
        self._buffer = []

        # Tenta enviar para API com retry
        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                response = httpx.post(
                    f"{self.api_url}/api/executions/{self.execution_id}/outputs/batch",
                    headers=self.headers,
                    json={"outputs": buffer_to_send},
                    timeout=self.API_TIMEOUT
                )
                response.raise_for_status()
                self._total_sent += len(buffer_to_send)
                return True

            except httpx.TimeoutException:
                if attempt < self.MAX_RETRIES:
                    time.sleep(1 * attempt)  # Backoff exponencial simples
                    continue

            except httpx.HTTPStatusError as e:
                if attempt < self.MAX_RETRIES and e.response.status_code >= 500:
                    time.sleep(1 * attempt)
                    continue

            except Exception:
                if attempt < self.MAX_RETRIES:
                    time.sleep(1 * attempt)
                    continue

        # Fallback: salva em arquivo local
        return self._save_fallback(buffer_to_send)

    def _save_fallback(self, outputs: list[dict[str, Any]]) -> bool:
        """
        Salva outputs em arquivo local como fallback.

        Args:
            outputs: Lista de outputs para salvar

        Returns:
            True se salvou com sucesso
        """
        try:
            self.fallback_dir.mkdir(parents=True, exist_ok=True)

            timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
            fallback_file = self.fallback_dir / f"outputs_fallback_{timestamp}.json"

            fallback_data = {
                "execution_id": self.execution_id,
                "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "outputs": outputs,
                "count": len(outputs)
            }

            with open(fallback_file, "w", encoding="utf-8") as f:
                json.dump(fallback_data, f, indent=2, ensure_ascii=False)

            self._total_failed += len(outputs)
            return True

        except Exception:
            # Se nem o fallback funcionar, perdemos os dados
            self._total_failed += len(outputs)
            return False

    def get_stats(self) -> dict[str, Any]:
        """
        Retorna estatisticas de outputs.

        Returns:
            Dicionario com contagens por status e totais
        """
        total = sum(self._stats.values())
        return {
            **self._stats,
            "total": total,
            "enviados_api": self._total_sent,
            "salvos_fallback": self._total_failed,
            "pendentes_buffer": len(self._buffer)
        }

    def __enter__(self) -> "MaestroOutputManager":
        """Entrada do context manager."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """
        Saida do context manager.
        Garante flush final e fallback em caso de erro.
        """
        try:
            self.flush()
        except Exception:
            # Em caso de erro no flush, tenta salvar fallback
            if self._buffer:
                self._save_fallback(self._buffer)
                self._buffer = []

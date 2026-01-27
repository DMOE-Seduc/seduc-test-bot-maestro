# Maestro - Guia de Desenvolvimento de Bots

Este documento descreve a arquitetura e os requisitos para criar bots RPA compatíveis com a plataforma Maestro.

---

## Sumário

1. [Visão Geral da Arquitetura](#1-visão-geral-da-arquitetura)
2. [Estrutura do Container (Dockerfile)](#2-estrutura-do-container-dockerfile)
3. [Interface de Entrada (Parâmetros)](#3-interface-de-entrada-parâmetros)
4. [Interface de Saída e Logs](#4-interface-de-saída-e-logs)
5. [Ciclo de Vida e Sinais](#5-ciclo-de-vida-e-sinais)
6. [Manifesto do Bot (__manifest__.py)](#6-manifesto-do-bot-__manifest__py)
7. [Exemplos Completos](#7-exemplos-completos)
8. [Checklist de Desenvolvimento](#8-checklist-de-desenvolvimento)
9. [Padrões de Output e Persistência de Dados](#9-padrões-de-output-e-persistência-de-dados)

---

## 1. Visão Geral da Arquitetura

### Fluxo de Execução

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│    Frontend     │────▶│     Backend     │────▶│  Bot Container  │
│   (React UI)    │     │    (FastAPI)    │     │    (Docker)     │
└─────────────────┘     └─────────────────┘     └─────────────────┘
        │                       │                       │
        │  1. Criar Bot         │  3. Clone Git         │
        │  2. Configurar        │  4. Build Image       │
        │  5. Executar          │  6. Run Container     │
        │                       │                       │
        │                       │  7. Captura Logs ◀────│
        │  8. WebSocket ◀───────│                       │
        │     (Real-time)       │  9. Stop Signal ─────▶│
        │                       │                       │
```

### Componentes Principais

| Componente | Tecnologia | Função |
|------------|------------|--------|
| Frontend | React + TypeScript | Interface de gerenciamento |
| Backend | FastAPI (Python) | API REST + WebSocket |
| Database | PostgreSQL | Persistência de dados |
| Cache | Redis | Rate limiting + cache |
| Containers | Docker | Isolamento de bots |
| Network | Docker Network | Comunicação interna |

### Rede Docker

Todos os containers (backend, bots, database) executam na rede `maestro_network`:

```yaml
networks:
  maestro_network:
    driver: bridge
```

---

## 2. Estrutura do Container (Dockerfile)

### 2.1 Requisitos Mínimos

Todo bot **DEVE** conter um `Dockerfile` na raiz do repositório.

```dockerfile
# ==================================
# Bot Example - Dockerfile
# ==================================

# Imagem base recomendada
FROM python:3.11-slim

# Metadata (obrigatório)
LABEL maintainer="seu-email@seduc.rs.gov.br"
LABEL version="1.0.0"
LABEL description="Descrição do bot"
LABEL maestro.bot="true"

# Diretório de trabalho
WORKDIR /app

# Variáveis de ambiente padrão
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BOT_ENV=production

# Instalar dependências do sistema (se necessário)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copiar requirements primeiro (cache de build)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copiar código do bot
COPY . .

# Criar usuário não-root (segurança)
RUN adduser --disabled-password --gecos '' botuser && \
    chown -R botuser:botuser /app
USER botuser

# Health check (opcional mas recomendado)
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "print('OK')" || exit 1

# Comando de entrada
ENTRYPOINT ["python", "main.py"]
```

### 2.2 Requisitos Obrigatórios

| Requisito | Descrição |
|-----------|-----------|
| `LABEL maestro.bot="true"` | Identifica container como bot Maestro |
| `ENTRYPOINT` ou `CMD` | Comando de execução do bot |
| `USER` não-root | Segurança: não executar como root |
| `PYTHONUNBUFFERED=1` | Logs em tempo real (Python) |

### 2.3 Multi-stage Build (Recomendado)

Para imagens menores e mais seguras:

```dockerfile
# Estágio de build
FROM python:3.11-slim as builder
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Estágio final
FROM python:3.11-slim
WORKDIR /app

# Labels obrigatórios
LABEL maestro.bot="true"

ENV PYTHONUNBUFFERED=1

# Copiar dependências do builder
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# Copiar código
COPY . .

# Usuário não-root
RUN adduser --disabled-password --gecos '' botuser
USER botuser

ENTRYPOINT ["python", "main.py"]
```

### 2.4 Requisitos de Recursos

Defina limites de recursos no container:

```yaml
# docker-compose.yml ou comando docker run
services:
  meu-bot:
    build: .
    deploy:
      resources:
        limits:
          cpus: '1.0'
          memory: 512M
        reservations:
          cpus: '0.25'
          memory: 128M
```

---

## 3. Interface de Entrada (Parâmetros)

O Maestro passa parâmetros para os bots através de **variáveis de ambiente**.

### 3.1 Variáveis de Ambiente Padrão

O Maestro injeta automaticamente as seguintes variáveis:

| Variável | Tipo | Descrição |
|----------|------|-----------|
| `MAESTRO_EXECUTION_ID` | UUID | ID único da execução |
| `MAESTRO_BOT_ID` | UUID | ID do bot |
| `MAESTRO_BOT_NAME` | string | Nome do bot |
| `MAESTRO_API_URL` | string | URL da API do Maestro |
| `MAESTRO_API_TOKEN` | string | Token JWT para autenticação |
| `MAESTRO_DEBUG` | boolean | Modo debug (`true`/`false`) |
| `MAESTRO_TIMEOUT` | int | Timeout em segundos |
| `MAESTRO_MAX_RETRIES` | int | Máximo de tentativas |
| `MAESTRO_PRIORITY` | string | Prioridade (`normal`/`high`) |
| `MAESTRO_WEBHOOK_URL` | string | URL para callbacks |

### 3.2 Variáveis Personalizadas

Defina variáveis customizadas no `__manifest__.py`:

```python
# __manifest__.py
{
    "parameters": [
        {
            "name": "DATABASE_URL",
            "type": "string",
            "required": True,
            "secret": True,
            "description": "URL de conexão com o banco"
        },
        {
            "name": "EXPORT_FORMAT",
            "type": "select",
            "options": ["csv", "xlsx", "json"],
            "default": "csv",
            "description": "Formato de exportação"
        },
        {
            "name": "DATE_RANGE_DAYS",
            "type": "integer",
            "min": 1,
            "max": 365,
            "default": 30,
            "description": "Dias para processar"
        }
    ]
}
```

### 3.3 Leitura de Parâmetros no Bot

```python
# main.py
import os
from typing import Optional

class BotConfig:
    """Configuração do bot a partir das variáveis de ambiente."""

    # Variáveis do Maestro (automáticas)
    execution_id: str = os.getenv("MAESTRO_EXECUTION_ID", "")
    bot_id: str = os.getenv("MAESTRO_BOT_ID", "")
    api_url: str = os.getenv("MAESTRO_API_URL", "http://localhost:8000")
    api_token: str = os.getenv("MAESTRO_API_TOKEN", "")
    debug_mode: bool = os.getenv("MAESTRO_DEBUG", "false").lower() == "true"
    timeout: int = int(os.getenv("MAESTRO_TIMEOUT", "3600"))

    # Variáveis personalizadas
    database_url: str = os.getenv("DATABASE_URL", "")
    export_format: str = os.getenv("EXPORT_FORMAT", "csv")
    date_range_days: int = int(os.getenv("DATE_RANGE_DAYS", "30"))

config = BotConfig()
```

### 3.4 Argumentos de CLI (Alternativo)

Se preferir usar argumentos de linha de comando:

```dockerfile
# Dockerfile
ENTRYPOINT ["python", "main.py"]
CMD ["--mode", "production"]
```

```python
# main.py
import argparse

parser = argparse.ArgumentParser()
parser.add_argument("--mode", default="production")
parser.add_argument("--debug", action="store_true")
args = parser.parse_args()
```

---

## 4. Interface de Saída e Logs

### 4.1 Níveis de Log Suportados

| Nível | Uso |
|-------|-----|
| `DEBUG` | Informações detalhadas para diagnóstico |
| `INFO` | Progresso normal da execução |
| `WARNING` | Situações inesperadas (mas não falhas) |
| `ERROR` | Erros que não interrompem a execução |
| `CRITICAL` | Erros fatais que interrompem o bot |

### 4.2 Formato de Log (stdout)

O Maestro captura logs de **stdout** e **stderr**. Use o formato JSON para melhor parsing:

```python
import json
import sys
from datetime import datetime
from typing import Optional, Dict, Any

class MaestroLogger:
    """Logger compatível com o Maestro."""

    LEVELS = {
        "DEBUG": 10,
        "INFO": 20,
        "WARNING": 30,
        "ERROR": 40,
        "CRITICAL": 50
    }

    def __init__(self, min_level: str = "INFO"):
        self.min_level = self.LEVELS.get(min_level, 20)

    def _log(
        self,
        level: str,
        message: str,
        details: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None
    ):
        if self.LEVELS.get(level, 0) < self.min_level:
            return

        log_entry = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": level.lower(),
            "message": message,
        }

        if details:
            log_entry["details"] = details

        if extra:
            log_entry["extra"] = extra

        # Saída para stdout (capturado pelo Maestro)
        print(json.dumps(log_entry, ensure_ascii=False), flush=True)

    def debug(self, message: str, **kwargs):
        self._log("DEBUG", message, **kwargs)

    def info(self, message: str, **kwargs):
        self._log("INFO", message, **kwargs)

    def warning(self, message: str, **kwargs):
        self._log("WARNING", message, **kwargs)

    def error(self, message: str, **kwargs):
        self._log("ERROR", message, **kwargs)

    def critical(self, message: str, **kwargs):
        self._log("CRITICAL", message, **kwargs)

# Uso
logger = MaestroLogger(min_level="DEBUG" if config.debug_mode else "INFO")
logger.info("Bot iniciado", extra={"version": "1.0.0"})
```

### 4.3 Reportando Progresso

Atualize o progresso via API ou logs estruturados:

```python
import httpx

class MaestroClient:
    """Cliente para comunicação com a API do Maestro."""

    def __init__(self, api_url: str, token: str, execution_id: str):
        self.api_url = api_url
        self.execution_id = execution_id
        self.headers = {"Authorization": f"Bearer {token}"}

    def update_progress(self, progress: int, stage: str):
        """
        Atualiza progresso da execução.

        Args:
            progress: Porcentagem (0-100)
            stage: Descrição da etapa atual
        """
        try:
            httpx.patch(
                f"{self.api_url}/api/executions/{self.execution_id}/progress",
                headers=self.headers,
                json={
                    "progresso": min(100, max(0, progress)),
                    "etapa_atual": stage
                },
                timeout=10
            )
        except Exception as e:
            logger.warning(f"Falha ao atualizar progresso: {e}")

    def add_log(self, level: str, message: str, details: str = None):
        """Envia log diretamente para a API."""
        try:
            httpx.post(
                f"{self.api_url}/api/executions/{self.execution_id}/logs",
                headers=self.headers,
                json={
                    "level": level,
                    "message": message,
                    "details": details
                },
                timeout=10
            )
        except Exception:
            pass  # Fallback: log vai para stdout

# Uso
client = MaestroClient(config.api_url, config.api_token, config.execution_id)
client.update_progress(25, "Processando dados...")
```

### 4.4 Formato de Saída Alternativo (Logs de Texto)

Se preferir logs de texto simples:

```
[2024-01-15T10:30:00Z] [INFO] Bot iniciado
[2024-01-15T10:30:01Z] [INFO] Conectando ao banco de dados...
[2024-01-15T10:30:02Z] [DEBUG] Query executada: SELECT * FROM users
[2024-01-15T10:30:05Z] [ERROR] Falha na conexão: timeout
```

O Maestro parseia automaticamente este formato usando regex.

### 4.5 Códigos de Saída

| Código | Significado |
|--------|-------------|
| `0` | Sucesso |
| `1` | Erro genérico |
| `2` | Erro de configuração |
| `3` | Erro de conexão |
| `124` | Timeout |
| `130` | Interrompido (SIGINT) |
| `143` | Terminado (SIGTERM) |

```python
import sys

def main():
    try:
        # Lógica do bot
        run_bot()
        sys.exit(0)  # Sucesso
    except ConfigurationError:
        logger.critical("Erro de configuração")
        sys.exit(2)
    except ConnectionError:
        logger.critical("Erro de conexão")
        sys.exit(3)
    except Exception as e:
        logger.critical(f"Erro fatal: {e}")
        sys.exit(1)
```

---

## 5. Ciclo de Vida e Sinais

### 5.1 Estados de Execução

```
┌──────────┐
│ PENDENTE │ ──────────────────────────────────────────┐
└────┬─────┘                                           │
     │ (start)                                         │
     ▼                                                 │
┌──────────────┐    (pause)    ┌──────────┐           │
│  EXECUTANDO  │ ────────────▶ │ PAUSADO  │           │
└──────┬───────┘               └────┬─────┘           │
       │                            │ (resume)         │
       │◀───────────────────────────┘                 │
       │                                               │
       ├─────────────────┬─────────────────┐          │
       │                 │                 │          │
       ▼                 ▼                 ▼          ▼
┌──────────┐      ┌──────────┐      ┌───────────┐  ┌─────────┐
│ SUCESSO  │      │   ERRO   │      │ CANCELADO │  │ TIMEOUT │
└──────────┘      └──────────┘      └───────────┘  └─────────┘
```

### 5.2 Tratamento de SIGTERM (Stop)

O Maestro envia `SIGTERM` quando o usuário clica em **Stop**. O bot deve:

1. Capturar o sinal
2. Finalizar operações em andamento gracefully
3. Salvar estado (se aplicável)
4. Encerrar com código apropriado

```python
import signal
import sys
from typing import Optional

class GracefulShutdown:
    """Gerencia shutdown graceful do bot."""

    shutdown_requested: bool = False

    def __init__(self):
        signal.signal(signal.SIGTERM, self._handle_sigterm)
        signal.signal(signal.SIGINT, self._handle_sigint)

    def _handle_sigterm(self, signum, frame):
        """Chamado quando SIGTERM é recebido (botão Stop)."""
        logger.warning("SIGTERM recebido - Iniciando shutdown graceful...")
        self.shutdown_requested = True

    def _handle_sigint(self, signum, frame):
        """Chamado quando SIGINT é recebido (Ctrl+C)."""
        logger.warning("SIGINT recebido - Interrompendo...")
        self.shutdown_requested = True

    def should_continue(self) -> bool:
        """Verifica se deve continuar processando."""
        return not self.shutdown_requested

# Uso
shutdown = GracefulShutdown()

def process_items(items: list):
    """Processa itens respeitando sinais de parada."""
    for i, item in enumerate(items):
        # Verifica sinal de parada a cada iteração
        if not shutdown.should_continue():
            logger.info(f"Shutdown solicitado. Processados {i}/{len(items)} itens.")
            save_checkpoint(i)  # Salvar progresso
            return False

        process_item(item)
        client.update_progress(
            progress=int((i + 1) / len(items) * 100),
            stage=f"Processando item {i + 1}/{len(items)}"
        )

    return True

def main():
    try:
        items = fetch_items()
        completed = process_items(items)

        if completed:
            logger.info("Processamento concluído com sucesso")
            sys.exit(0)
        else:
            logger.info("Processamento interrompido pelo usuário")
            sys.exit(143)  # SIGTERM

    except Exception as e:
        logger.critical(f"Erro fatal: {e}")
        sys.exit(1)
```

### 5.3 Tratamento de Timeout

O Maestro configura um timeout (padrão: 3600s). Implemente verificação interna:

```python
import time
from functools import wraps

def with_timeout(timeout_seconds: int):
    """Decorator para adicionar timeout a funções."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            start_time = time.time()

            def check_timeout():
                if time.time() - start_time > timeout_seconds:
                    raise TimeoutError(f"Operação excedeu {timeout_seconds}s")

            # Passa função de verificação para a função decorada
            kwargs['check_timeout'] = check_timeout
            return func(*args, **kwargs)

        return wrapper
    return decorator

@with_timeout(config.timeout)
def run_bot(check_timeout=None):
    """Lógica principal do bot."""
    items = fetch_items()

    for item in items:
        check_timeout()  # Verifica timeout
        process_item(item)
```

### 5.4 Checkpoints e Recuperação

Para bots de longa duração, implemente checkpoints:

```python
import json
from pathlib import Path

CHECKPOINT_FILE = Path("/tmp/bot_checkpoint.json")

def save_checkpoint(data: dict):
    """Salva checkpoint para recuperação."""
    CHECKPOINT_FILE.write_text(json.dumps(data))
    logger.debug(f"Checkpoint salvo: {data}")

def load_checkpoint() -> dict:
    """Carrega checkpoint anterior."""
    if CHECKPOINT_FILE.exists():
        data = json.loads(CHECKPOINT_FILE.read_text())
        logger.info(f"Recuperando do checkpoint: {data}")
        return data
    return {}

def clear_checkpoint():
    """Remove checkpoint após sucesso."""
    if CHECKPOINT_FILE.exists():
        CHECKPOINT_FILE.unlink()

# Uso
def main():
    checkpoint = load_checkpoint()
    start_index = checkpoint.get("last_processed", 0)

    items = fetch_items()

    for i in range(start_index, len(items)):
        if not shutdown.should_continue():
            save_checkpoint({"last_processed": i})
            sys.exit(143)

        process_item(items[i])

    clear_checkpoint()
    sys.exit(0)
```

---

## 6. Manifesto do Bot (__manifest__.py)

O arquivo `__manifest__.py` na raiz do repositório define metadados e configuração do bot.

### 6.1 Estrutura Completa

```python
# __manifest__.py

MANIFEST = {
    # ========================================
    # IDENTIFICAÇÃO (obrigatório)
    # ========================================
    "name": "bot-relatorio-financeiro",
    "display_name": "Relatório Financeiro",
    "version": "1.2.0",
    "description": "Gera relatórios financeiros automatizados do sistema SIAFI",

    # ========================================
    # AUTOR E SUPORTE
    # ========================================
    "author": "Equipe de Automação SEDUC",
    "email": "automacao@seduc.rs.gov.br",
    "repository": "https://github.com/seduc-rs/bot-relatorio-financeiro",

    # ========================================
    # CATEGORIA E TAGS
    # ========================================
    "category": "report",  # scraper, api, report, sync, notification, other
    "tags": ["financeiro", "siafi", "relatório", "diário"],

    # ========================================
    # ÍCONE E COR (exibição no UI)
    # ========================================
    "icon": "file-text",  # Nome do ícone Lucide
    "color": "#4F46E5",   # Cor hexadecimal

    # ========================================
    # CONFIGURAÇÃO DE EXECUÇÃO
    # ========================================
    "execution": {
        "entrypoint": "python main.py",  # Comando de execução
        "timeout_seconds": 3600,          # Timeout padrão (1 hora)
        "max_retries": 3,                 # Tentativas em caso de falha
        "retry_delay_seconds": 60,        # Delay entre tentativas
    },

    # ========================================
    # RECURSOS NECESSÁRIOS
    # ========================================
    "resources": {
        "cpu_limit": "1.0",       # Núcleos de CPU
        "memory_limit": "512M",   # Limite de memória
        "memory_request": "128M", # Memória reservada
    },

    # ========================================
    # PARÂMETROS DE CONFIGURAÇÃO
    # ========================================
    "parameters": [
        {
            "name": "DATABASE_URL",
            "display_name": "URL do Banco de Dados",
            "type": "string",
            "required": True,
            "secret": True,
            "description": "URL de conexão PostgreSQL",
            "placeholder": "postgresql://user:pass@host:5432/db"
        },
        {
            "name": "EXPORT_FORMAT",
            "display_name": "Formato de Exportação",
            "type": "select",
            "options": [
                {"value": "csv", "label": "CSV"},
                {"value": "xlsx", "label": "Excel"},
                {"value": "pdf", "label": "PDF"}
            ],
            "default": "xlsx",
            "description": "Formato do arquivo de saída"
        },
        {
            "name": "DATE_RANGE_DAYS",
            "display_name": "Período (dias)",
            "type": "integer",
            "min": 1,
            "max": 365,
            "default": 30,
            "description": "Quantidade de dias para processar"
        },
        {
            "name": "INCLUDE_CHARTS",
            "display_name": "Incluir Gráficos",
            "type": "boolean",
            "default": True,
            "description": "Gerar gráficos no relatório"
        },
        {
            "name": "EMAIL_RECIPIENTS",
            "display_name": "Destinatários",
            "type": "array",
            "item_type": "email",
            "description": "Emails para envio do relatório",
            "placeholder": "email@seduc.rs.gov.br"
        }
    ],

    # ========================================
    # DEPENDÊNCIAS EXTERNAS
    # ========================================
    "dependencies": {
        "services": ["postgresql", "redis"],  # Serviços necessários
        "apis": ["siafi-api", "email-service"],  # APIs externas
    },

    # ========================================
    # AGENDAMENTO PADRÃO (opcional)
    # ========================================
    "default_schedule": {
        "type": "daily",
        "time": "08:00",
        "timezone": "America/Sao_Paulo"
    },

    # ========================================
    # NOTIFICAÇÕES
    # ========================================
    "notifications": {
        "on_success": True,
        "on_error": True,
        "on_timeout": True,
        "channels": ["email", "webhook"]
    },

    # ========================================
    # SAÚDE E MONITORAMENTO
    # ========================================
    "health": {
        "check_endpoint": "/health",
        "check_interval_seconds": 30
    },

    # ========================================
    # COMPATIBILIDADE
    # ========================================
    "maestro": {
        "min_version": "1.0.0",
        "max_version": "2.0.0"
    }
}
```

### 6.2 Tipos de Parâmetros

| Tipo | Campos | Descrição |
|------|--------|-----------|
| `string` | `min_length`, `max_length`, `pattern`, `placeholder` | Texto livre |
| `integer` | `min`, `max`, `step` | Número inteiro |
| `float` | `min`, `max`, `precision` | Número decimal |
| `boolean` | - | Verdadeiro/Falso |
| `select` | `options: [{value, label}]` | Seleção única |
| `multiselect` | `options: [{value, label}]` | Seleção múltipla |
| `array` | `item_type`, `min_items`, `max_items` | Lista de valores |
| `date` | `min_date`, `max_date`, `format` | Data |
| `datetime` | `min`, `max`, `timezone` | Data e hora |
| `email` | - | Email válido |
| `url` | `protocols` | URL válida |
| `file` | `accept`, `max_size` | Upload de arquivo |

### 6.3 Validação do Manifesto

```python
# validate_manifest.py
import sys
from pathlib import Path

REQUIRED_FIELDS = ["name", "display_name", "version", "description"]
VALID_CATEGORIES = ["scraper", "api", "report", "sync", "notification", "other"]
VALID_PARAM_TYPES = ["string", "integer", "float", "boolean", "select",
                     "multiselect", "array", "date", "datetime", "email", "url", "file"]

def validate_manifest(manifest: dict) -> list:
    """Valida manifesto e retorna lista de erros."""
    errors = []

    # Campos obrigatórios
    for field in REQUIRED_FIELDS:
        if field not in manifest:
            errors.append(f"Campo obrigatório ausente: {field}")

    # Categoria válida
    if manifest.get("category") and manifest["category"] not in VALID_CATEGORIES:
        errors.append(f"Categoria inválida: {manifest['category']}")

    # Parâmetros
    for param in manifest.get("parameters", []):
        if "name" not in param:
            errors.append("Parâmetro sem nome")
        if "type" not in param:
            errors.append(f"Parâmetro {param.get('name')} sem tipo")
        elif param["type"] not in VALID_PARAM_TYPES:
            errors.append(f"Tipo inválido: {param['type']}")

        if param.get("type") == "select" and "options" not in param:
            errors.append(f"Parâmetro select {param.get('name')} sem opções")

    return errors

if __name__ == "__main__":
    manifest_path = Path("__manifest__.py")
    if not manifest_path.exists():
        print("ERRO: __manifest__.py não encontrado")
        sys.exit(1)

    exec(manifest_path.read_text())
    errors = validate_manifest(MANIFEST)

    if errors:
        print("Erros de validação:")
        for error in errors:
            print(f"  - {error}")
        sys.exit(1)

    print("Manifesto válido!")
    sys.exit(0)
```

---

## 7. Exemplos Completos

### 7.1 Bot Mínimo

```
meu-bot/
├── __manifest__.py
├── Dockerfile
├── requirements.txt
└── main.py
```

**__manifest__.py:**
```python
MANIFEST = {
    "name": "bot-exemplo-minimo",
    "display_name": "Exemplo Mínimo",
    "version": "1.0.0",
    "description": "Bot de exemplo com estrutura mínima",
    "category": "other",
    "icon": "bot",
    "color": "#4F46E5",
    "execution": {
        "entrypoint": "python main.py",
        "timeout_seconds": 300,
    },
    "parameters": []
}
```

**Dockerfile:**
```dockerfile
FROM python:3.11-slim
LABEL maestro.bot="true"
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN adduser --disabled-password --gecos '' botuser
USER botuser
ENTRYPOINT ["python", "main.py"]
```

**requirements.txt:**
```
httpx>=0.25.0
```

**main.py:**
```python
import os
import sys
import json
import signal
from datetime import datetime

# Configuração
EXECUTION_ID = os.getenv("MAESTRO_EXECUTION_ID", "local")
DEBUG = os.getenv("MAESTRO_DEBUG", "false").lower() == "true"

# Logger
def log(level: str, message: str):
    print(json.dumps({
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "level": level,
        "message": message
    }), flush=True)

# Shutdown graceful
shutdown_requested = False

def handle_sigterm(signum, frame):
    global shutdown_requested
    log("warning", "SIGTERM recebido - encerrando...")
    shutdown_requested = True

signal.signal(signal.SIGTERM, handle_sigterm)

# Lógica do bot
def main():
    log("info", f"Bot iniciado - Execution ID: {EXECUTION_ID}")

    for i in range(10):
        if shutdown_requested:
            log("info", "Shutdown solicitado")
            sys.exit(143)

        log("info", f"Processando etapa {i+1}/10")
        # Simula trabalho
        import time
        time.sleep(1)

    log("info", "Bot finalizado com sucesso")
    sys.exit(0)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("critical", f"Erro fatal: {str(e)}")
        sys.exit(1)
```

### 7.2 Bot Completo com Todas Features

```
bot-relatorio-completo/
├── __manifest__.py
├── Dockerfile
├── requirements.txt
├── main.py
├── config.py
├── logger.py
├── maestro_client.py
├── processors/
│   ├── __init__.py
│   └── data_processor.py
└── tests/
    └── test_processor.py
```

Veja o repositório de exemplo: `https://github.com/seduc-rs/bot-template`

---

## 8. Checklist de Desenvolvimento

### Antes de Publicar

- [ ] **Dockerfile**
  - [ ] Label `maestro.bot="true"` presente
  - [ ] Usuário não-root configurado
  - [ ] `PYTHONUNBUFFERED=1` definido
  - [ ] Multi-stage build (recomendado)

- [ ] **__manifest__.py**
  - [ ] Campos obrigatórios preenchidos
  - [ ] Parâmetros documentados
  - [ ] Versão semântica correta

- [ ] **Logs**
  - [ ] Formato JSON ou texto estruturado
  - [ ] Níveis de log apropriados
  - [ ] Progresso reportado

- [ ] **Sinais**
  - [ ] SIGTERM tratado
  - [ ] Shutdown graceful implementado
  - [ ] Códigos de saída corretos

- [ ] **Testes**
  - [ ] Testes unitários passando
  - [ ] Build do Docker funciona
  - [ ] Execução local testada

### Comandos de Validação

```bash
# Validar manifesto
python validate_manifest.py

# Build do container
docker build -t meu-bot:test .

# Testar localmente
docker run --rm \
  -e MAESTRO_EXECUTION_ID=test-123 \
  -e MAESTRO_DEBUG=true \
  meu-bot:test

# Testar SIGTERM
docker run --rm -d --name test-bot meu-bot:test
sleep 5
docker stop test-bot  # Envia SIGTERM
docker logs test-bot
```

---

## 9. Padrões de Output e Persistência de Dados

O Maestro diferencia dois tipos de saídas: **logs técnicos** (para debug e troubleshooting) e **outputs de negócio** (dados estruturados para dashboards e relatórios).

### 9.1 Logs vs Outputs: Entenda a Diferença

| Aspecto | Log Técnico | Output de Negócio |
|---------|-------------|-------------------|
| **Propósito** | Debug, rastreio, troubleshooting | Resultados, métricas, BI |
| **Exemplo** | "Conectando ao banco..." | "PDF #123 baixado: R$ 1.500,00" |
| **Formato** | Texto livre ou JSON | Estruturado (campos fixos + payload) |
| **Público** | Desenvolvedores, DevOps | Gestores, Analistas |
| **Método** | `logger.info("...")` | `output.registrar(...)` |
| **Retenção** | Temporária (dias) | Permanente (meses/anos) |
| **Visualização** | Aba "Logs" | Aba "Outputs" |

### 9.2 Quando Usar Cada Um

**Use `logger.info()` para:**
- Início/fim de etapas técnicas
- Conexões, timeouts, retries
- Debug de fluxo
- Mensagens para desenvolvedores

**Use `output.registrar()` para:**
- Cada item processado (PDF, nota, matrícula)
- Valores extraídos (R$, quantidades)
- Status de negócio (aprovado, rejeitado)
- Dados para dashboards/relatórios

### 9.3 Sucesso Técnico vs Sucesso de Negócio

| Cenário | Exit Code | Output Status |
|---------|-----------|---------------|
| Bot executou, processou 100 PDFs | 0 (sucesso) | 100x sucesso |
| Bot executou, 5 PDFs falharam | 0 (sucesso) | 95x sucesso, 5x erro |
| Bot crashou por erro de código | 1 (erro) | N/A |
| Bot executou, nenhum PDF encontrado | 0 (sucesso) | 0 outputs |

**Regra:** O bot retorna `exit code 0` se completou sua lógica, mesmo que itens individuais tenham falhado.

### 9.4 Classe MaestroOutputManager

Use esta classe no seu bot para registrar outputs de negócio:

```python
import httpx
import logging

logger = logging.getLogger(__name__)


class MaestroOutputManager:
    """Gerenciador de outputs de negócio para bots Maestro."""

    def __init__(self, api_url: str, token: str, execution_id: str):
        self.api_url = api_url
        self.execution_id = execution_id
        self.headers = {"Authorization": f"Bearer {token}"}
        self._buffer = []
        self._stats = {"sucesso": 0, "erro": 0, "ignorado": 0, "parcial": 0}

    def registrar(
        self,
        item_type: str,
        status: str = "sucesso",
        item_id: str = None,
        mensagem: str = None,
        payload: dict = None,
        valor: float = None
    ):
        """
        Registra um item processado.

        Args:
            item_type: Tipo do item ("pdf", "nota_fiscal", "matricula", etc)
            status: "sucesso", "erro", "ignorado", "parcial"
            item_id: Identificador externo (CNPJ, protocolo, número)
            mensagem: Mensagem descritiva curta (max 500 chars)
            payload: Dados específicos em dict (será salvo como JSON)
            valor: Valor numérico para agregações (soma, média)

        Exemplo:
            output.registrar(
                item_type="pdf",
                status="sucesso",
                item_id="2024/001234",
                payload={"paginas": 5, "tamanho_kb": 1024},
                valor=1500.00
            )
        """
        output = {
            "item_type": item_type,
            "status": status,
            "item_id": item_id,
            "mensagem": mensagem,
            "payload": payload,
            "valor_numerico": valor
        }
        self._buffer.append(output)
        self._stats[status] = self._stats.get(status, 0) + 1

        # Flush automático a cada 50 itens
        if len(self._buffer) >= 50:
            self.flush()

    def flush(self):
        """Envia buffer para a API."""
        if not self._buffer:
            return

        try:
            response = httpx.post(
                f"{self.api_url}/api/executions/{self.execution_id}/outputs/batch",
                headers=self.headers,
                json={"outputs": self._buffer},
                timeout=30
            )
            response.raise_for_status()
            self._buffer = []
        except Exception as e:
            logger.warning(f"Falha ao enviar outputs: {e}")

    def get_stats(self) -> dict:
        """Retorna estatísticas locais."""
        return self._stats.copy()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.flush()
```

### 9.5 Exemplo de Uso no Bot

```python
import os
import sys
from config import BotConfig
from maestro_output import MaestroOutputManager
from logger import MaestroLogger

config = BotConfig()
logger = MaestroLogger(min_level="DEBUG" if config.debug_mode else "INFO")

# Inicializa gerenciador de outputs
output_manager = MaestroOutputManager(
    api_url=config.api_url,
    token=config.api_token,
    execution_id=config.execution_id
)

def processar_pdfs(pdfs: list):
    """Processa lista de PDFs."""
    for pdf in pdfs:
        logger.info(f"Processando PDF: {pdf.numero}")  # Log técnico

        try:
            resultado = baixar_e_processar(pdf)

            # Output de negócio - SUCESSO
            output_manager.registrar(
                item_type="pdf",
                status="sucesso",
                item_id=pdf.numero,
                payload={
                    "tamanho_kb": resultado.size,
                    "paginas": resultado.pages,
                    "origem": pdf.fonte
                },
                valor=resultado.valor_documento
            )

        except DuplicadoError:
            # Output de negócio - IGNORADO
            output_manager.registrar(
                item_type="pdf",
                status="ignorado",
                item_id=pdf.numero,
                mensagem="PDF já processado anteriormente"
            )

        except ProcessamentoError as e:
            logger.error(f"Erro ao processar {pdf.numero}: {e}")  # Log técnico

            # Output de negócio - ERRO
            output_manager.registrar(
                item_type="pdf",
                status="erro",
                item_id=pdf.numero,
                mensagem=str(e)[:500]  # Trunca se necessário
            )

def main():
    logger.info("Bot iniciado")

    try:
        pdfs = buscar_pdfs_pendentes()
        logger.info(f"Encontrados {len(pdfs)} PDFs para processar")

        processar_pdfs(pdfs)

        # Garante envio final dos outputs
        output_manager.flush()

        # Log das estatísticas
        stats = output_manager.get_stats()
        logger.info(f"Processamento concluído: {stats}")

        sys.exit(0)

    except Exception as e:
        logger.critical(f"Erro fatal: {e}")
        output_manager.flush()  # Tenta salvar outputs antes de sair
        sys.exit(1)

if __name__ == "__main__":
    main()
```

### 9.6 Estrutura do Output

Cada output registrado contém:

| Campo | Tipo | Obrigatório | Descrição |
|-------|------|-------------|-----------|
| `item_type` | string | Sim | Tipo do item (ex: "pdf", "nota_fiscal") |
| `status` | enum | Sim | sucesso, erro, ignorado, parcial |
| `item_id` | string | Não | Identificador externo do item |
| `mensagem` | string | Não | Mensagem curta (max 500 chars) |
| `payload` | JSON | Não | Dados específicos do bot |
| `valor_numerico` | float | Não | Valor para agregação |

### 9.7 Visualização no Frontend

Os outputs são exibidos na aba "Outputs" da página de detalhes do bot, com:

- **Cards de estatísticas**: Total, Sucesso, Erro, Ignorado, Valor Total
- **Gráficos**: Distribuição por status, evolução diária
- **Tabela de registros**: Com filtros por execução, tipo, status, data
- **Exportação**: Download em CSV/JSON

### 9.8 Boas Práticas

1. **Seja consistente com `item_type`**: Use nomes descritivos e padronizados
2. **Use `item_id` para rastreabilidade**: Facilita buscar itens específicos
3. **Limite `mensagem` a informações essenciais**: Detalhes vão no `payload`
4. **Use `valor_numerico` para métricas**: Permite somas e médias no dashboard
5. **Faça `flush()` antes de encerrar**: Garante que todos outputs sejam salvos
6. **Trate erros individualmente**: Não pare o bot por um item com erro

---

## Referências

- [Modelo Bot](../backend/app/models/bot.py)
- [Modelo Execution](../backend/app/models/execution.py)
- [Modelo ExecutionOutput](../backend/app/models/execution.py)
- [API de Bots](../backend/app/routers/bots.py)
- [API de Execuções](../backend/app/routers/executions.py)
- [API Contract](./API_CONTRACT.md)
- [Docker Best Practices](https://docs.docker.com/develop/develop-images/dockerfile_best-practices/)

---

**Versão:** 1.0.0
**Última atualização:** Janeiro 2024
**Mantido por:** Equipe de Desenvolvimento Maestro
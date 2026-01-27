# ==============================================================================
# seduc-test-bot-maestro - Dockerfile
# ==============================================================================
# Bot para validação de infraestrutura da plataforma Maestro
# Simula cenários de sucesso, lentidão e falha (Chaos Mode)
#
# Build:
#   docker build -t dummy-validation-bot:latest .
#
# Run:
#   docker run --rm -e MAESTRO_EXECUTION_ID=test-123 dummy-validation-bot:latest
# ==============================================================================

# ------------------------------------------------------------------------------
# Stage 1: Base com dependências do sistema
# ------------------------------------------------------------------------------
FROM python:3.11-slim AS base

# Labels obrigatórios para o Maestro
LABEL maintainer="infra@seduc.rs.gov.br"
LABEL version="1.0.0"
LABEL description="Bot de validação de infraestrutura - Chaos Mode"
LABEL maestro.bot="true"

# Variáveis de ambiente para Python
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Instalar dependências do sistema necessárias para o Playwright
RUN apt-get update && apt-get install -y --no-install-recommends \
    # Dependências básicas
    curl \
    wget \
    gnupg \
    # Dependências para o Chromium (Playwright)
    libnss3 \
    libnspr4 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libdbus-1-3 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libasound2 \
    libpango-1.0-0 \
    libcairo2 \
    libatspi2.0-0 \
    libgtk-3-0 \
    # Fontes
    fonts-liberation \
    fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# ------------------------------------------------------------------------------
# Stage 2: Instalação de dependências Python
# ------------------------------------------------------------------------------
FROM base AS dependencies

WORKDIR /app

# Copiar requirements e instalar dependências
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Instalar browsers do Playwright (apenas Chromium para reduzir tamanho)
RUN playwright install chromium \
    && playwright install-deps chromium

# ------------------------------------------------------------------------------
# Stage 3: Imagem final
# ------------------------------------------------------------------------------
FROM dependencies AS final

WORKDIR /app

# Copiar código do bot
COPY __manifest__.py .
COPY main.py .
COPY maestro_output.py .

# Criar diretório de output
RUN mkdir -p /app/output

# Criar usuário não-root para segurança
RUN adduser --disabled-password --gecos '' --uid 1000 botuser \
    && chown -R botuser:botuser /app

# Mudar para usuário não-root
USER botuser

# Variáveis de ambiente padrão do bot
ENV BOT_OUTPUT_DIR=/app/output \
    CHAOS_PROFILE=random \
    NUM_SITES=random \
    GENERATE_SCREENSHOTS=true

# Health check (verifica se Python está funcional)
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import playwright; print('OK')" || exit 1

# Expor diretório de output como volume (opcional)
VOLUME ["/app/output"]

# Comando de entrada
ENTRYPOINT ["python", "main.py"]
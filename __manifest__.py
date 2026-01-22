# -*- coding: utf-8 -*-
"""
Manifesto do Bot - Metadados para a Plataforma Maestro
======================================================
Este arquivo define as informações do bot para registro e gerenciamento.
Segue o padrão definido em BOT_DEVELOPMENT_GUIDE.md
"""

MANIFEST = {
    # ========================================
    # IDENTIFICAÇÃO (obrigatório)
    # ========================================
    "name": "seduc-test-bot-maestro,",
    "display_name": "Bot de teste Maestro",
    "version": "1.0.0",
    "description": "Bot de validação de infraestrutura para testar WebSockets, Logs e Persistência da plataforma Maestro. Simula cenários de sucesso, lentidão e falha (Chaos Mode).",

    # ========================================
    # AUTOR E SUPORTE
    # ========================================
    "author": "Equipe de Infraestrutura",
    "email": "infra@seduc.rs.gov.br",
    "repository": "https://github.com/seduc-rs/seduc-test-bot-maestro",

    # ========================================
    # CATEGORIA E TAGS
    # ========================================
    "category": "other",  # scraper, api, report, sync, notification, other
    "tags": ["validation", "testing", "dummy", "chaos-mode", "infrastructure", "websocket"],

    # ========================================
    # ÍCONE E COR (exibição no UI)
    # ========================================
    "icon": "bug",  # Nome do ícone Lucide
    "color": "#EF4444",  # Vermelho para indicar bot de teste

    # ========================================
    # CONFIGURAÇÃO DE EXECUÇÃO
    # ========================================
    "execution": {
        "entrypoint": "python main.py",
        "timeout_seconds": 300,  # 5 minutos máximo
        "max_retries": 0,  # Não repetir (é um teste)
        "retry_delay_seconds": 0,
    },

    # ========================================
    # RECURSOS NECESSÁRIOS
    # ========================================
    "resources": {
        "cpu_limit": "1.0",
        "memory_limit": "1G",  # Playwright precisa de mais memória
        "memory_request": "256M",
    },

    # ========================================
    # PARÂMETROS DE CONFIGURAÇÃO
    # ========================================
    "parameters": [
        {
            "name": "CHAOS_PROFILE",
            "display_name": "Perfil de Execução",
            "type": "select",
            "options": [
                {"value": "random", "label": "Aleatório (Chaos Mode)"},
                {"value": "fast", "label": "Rápido (< 10s)"},
                {"value": "slow", "label": "Lento (com delays)"},
                {"value": "failure", "label": "Falha Simulada"},
            ],
            "default": "random",
            "description": "Define o comportamento do bot. 'Aleatório' sorteia entre os perfis."
        },
        {
            "name": "NUM_SITES",
            "display_name": "Quantidade de Sites",
            "type": "select",
            "options": [
                {"value": "random", "label": "Aleatório (2-3)"},
                {"value": "2", "label": "2 sites"},
                {"value": "3", "label": "3 sites"},
            ],
            "default": "random",
            "description": "Quantos sites de demonstração visitar"
        },
        {
            "name": "GENERATE_SCREENSHOTS",
            "display_name": "Gerar Screenshots",
            "type": "boolean",
            "default": True,
            "description": "Capturar screenshots de cada site visitado"
        },
    ],

    # ========================================
    # PERFIS DE EXECUÇÃO (Chaos Mode)
    # ========================================
    "chaos_profiles": {
        "fast": {
            "description": "Execução rápida (< 10s)",
            "weight": 0.4,
        },
        "slow": {
            "description": "Execução lenta com sleeps aleatórios (30-60s)",
            "weight": 0.4,
        },
        "failure": {
            "description": "Simula falha crítica no meio do processo",
            "weight": 0.2,
        },
    },

    # ========================================
    # SITES ALVO PARA DEMONSTRAÇÃO
    # ========================================
    "target_sites": [
        {"name": "SauceDemo", "url": "https://www.saucedemo.com"},
        {"name": "The Internet", "url": "https://the-internet.herokuapp.com"},
        {"name": "DemoQA", "url": "https://demoqa.com"},
        {"name": "Books ToScrape", "url": "https://books.toscrape.com"},
    ],

    # ========================================
    # SAÍDAS ESPERADAS
    # ========================================
    "outputs": {
        "artifacts": ["output_data.json", "execution_report.json"],
        "screenshots": ["screenshot_*.png"],
    },

    # ========================================
    # NOTIFICAÇÕES
    # ========================================
    "notifications": {
        "on_success": True,
        "on_error": True,
        "on_timeout": True,
        "channels": ["webhook"],
    },

    # ========================================
    # COMPATIBILIDADE
    # ========================================
    "maestro": {
        "min_version": "1.0.0",
    },
}

# Exporta para acesso direto
__version__ = MANIFEST["version"]
__author__ = MANIFEST["author"]
__description__ = MANIFEST["description"]
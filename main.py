#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
seduc-test-bot-maestro - Chaos Mode
=================================
Bot para validação de infraestrutura da plataforma Maestro.
Simula diferentes cenários de execução para testar WebSockets, Logs e Persistência.

Perfis de Execução (Chaos Mode):
- FAST: Execução rápida (< 10s)
- SLOW: Execução lenta com sleeps aleatórios (30-60s)
- FAILURE: Simula falha crítica no meio do processo

Uso:
    python main.py

Variáveis de Ambiente:
    MAESTRO_EXECUTION_ID: ID único da execução
    CHAOS_PROFILE: fast|slow|failure|random (default: random)
    NUM_SITES: 2|3|random (default: random)
    GENERATE_SCREENSHOTS: true|false (default: true)
"""

import asyncio
import json
import os
import random
import signal
import sys
import time
from datetime import datetime, UTC
from enum import Enum
from pathlib import Path
from typing import Any

from faker import Faker
from playwright.async_api import async_playwright, Browser, Page, BrowserContext

from maestro_output import MaestroOutputManager


# ============================================================================
# CONFIGURAÇÕES E CONSTANTES
# ============================================================================

class ExecutionProfile(Enum):
    """Perfis de execução do Chaos Mode."""
    FAST = "fast"
    SLOW = "slow"
    FAILURE = "failure"


# Sites de demonstração públicos para scraping
TARGET_SITES = [
    {
        "name": "SauceDemo",
        "url": "https://www.saucedemo.com",
        "selector": ".inventory_item_name",
        "type": "ecommerce",
    },
    {
        "name": "The Internet",
        "url": "https://the-internet.herokuapp.com",
        "selector": "li a",
        "type": "demo",
    },
    {
        "name": "DemoQA",
        "url": "https://demoqa.com",
        "selector": ".card-body h5",
        "type": "qa",
    },
    {
        "name": "Books ToScrape",
        "url": "https://books.toscrape.com",
        "selector": ".product_pod h3 a",
        "type": "ecommerce",
    },
]

# Probabilidades dos perfis (total = 1.0)
PROFILE_WEIGHTS = {
    ExecutionProfile.FAST: 0.4,
    ExecutionProfile.SLOW: 0.4,
    ExecutionProfile.FAILURE: 0.2,
}


# ============================================================================
# CONFIGURAÇÃO DO BOT (Variáveis de Ambiente)
# ============================================================================

class BotConfig:
    """Configuração do bot a partir das variáveis de ambiente do Maestro."""

    # Variáveis do Maestro (automáticas)
    execution_id: str = os.getenv("MAESTRO_EXECUTION_ID", f"local-{int(time.time())}")
    bot_id: str = os.getenv("MAESTRO_BOT_ID", "dummy-validation-bot")
    bot_name: str = os.getenv("MAESTRO_BOT_NAME", "seduc-test-bot-maestro")
    api_url: str = os.getenv("MAESTRO_API_URL", "http://localhost:8000")
    api_token: str = os.getenv("MAESTRO_API_TOKEN", "")
    debug_mode: bool = os.getenv("MAESTRO_DEBUG", "false").lower() == "true"
    timeout: int = int(os.getenv("MAESTRO_TIMEOUT", "300"))

    # Variáveis personalizadas do bot
    chaos_profile: str = os.getenv("CHAOS_PROFILE", "random")
    num_sites: str = os.getenv("NUM_SITES", "random")
    generate_screenshots: bool = os.getenv("GENERATE_SCREENSHOTS", "true").lower() == "true"

    # Diretório de output
    output_dir: Path = Path(os.getenv("BOT_OUTPUT_DIR", "./output"))


config = BotConfig()


# ============================================================================
# LOGGER ESTRUTURADO (JSON para WebSocket Streaming)
# ============================================================================

class StructuredLogger:
    """
    Logger que emite logs estruturados em JSON para WebSocket streaming.

    Formato de saída:
    {
        "timestamp": "2024-01-15T10:30:00Z",
        "level": "INFO",
        "bot": "dummy-validation-bot",
        "execution_id": "uuid",
        "message": "Mensagem do log",
        "progress": 50,           # Opcional: para barra de progresso
        "status": "processing",   # Opcional: pending|processing|completed|error
        ...extra_fields
    }
    """

    LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}

    def __init__(self, bot_name: str = "dummy-validation-bot", min_level: str = "INFO"):
        self.bot_name = bot_name
        self.min_level = self.LEVELS.get(min_level.upper(), 20)
        self.start_time = time.time()
        self.execution_id = config.execution_id

    def _emit(self, level: str, message: str, **kwargs) -> None:
        """Emite um log estruturado em JSON para stdout."""
        if self.LEVELS.get(level, 0) < self.min_level:
            return

        log_entry = {
            "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "level": level,
            "bot": self.bot_name,
            "execution_id": self.execution_id,
            "message": message,
            "elapsed_seconds": round(time.time() - self.start_time, 2),
            **kwargs,
        }
        # IMPORTANTE: flush=True para streaming em tempo real via WebSocket
        print(json.dumps(log_entry, ensure_ascii=False), flush=True)

    def debug(self, message: str, **kwargs) -> None:
        self._emit("DEBUG", message, **kwargs)

    def info(self, message: str, **kwargs) -> None:
        self._emit("INFO", message, **kwargs)

    def warning(self, message: str, **kwargs) -> None:
        self._emit("WARNING", message, **kwargs)

    def error(self, message: str, **kwargs) -> None:
        self._emit("ERROR", message, **kwargs)

    def critical(self, message: str, **kwargs) -> None:
        self._emit("CRITICAL", message, **kwargs)

    def progress(self, percent: int, status: str, message: str, **kwargs) -> None:
        """
        Emite log de progresso para atualização da barra de progresso no Frontend.

        Args:
            percent: Porcentagem de conclusão (0-100)
            status: Estado atual (pending|processing|completed|error|cancelled)
            message: Descrição da etapa atual
        """
        self._emit(
            "INFO",
            message,
            progress=min(100, max(0, percent)),
            status=status,
            **kwargs,
        )


# Instância global do logger
logger = StructuredLogger(
    bot_name=config.bot_name,
    min_level="DEBUG" if config.debug_mode else "INFO"
)


# ============================================================================
# GRACEFUL SHUTDOWN (SIGTERM/SIGINT)
# ============================================================================

class GracefulShutdown:
    """
    Gerenciador de shutdown gracioso para sinais SIGTERM/SIGINT.

    Usado quando o usuário clica no botão "Parar" no Maestro.
    """

    def __init__(self):
        self.shutdown_requested = False
        self.shutdown_reason: str | None = None
        self._setup_signal_handlers()

    def _setup_signal_handlers(self) -> None:
        """Configura handlers para sinais de terminação."""
        signal.signal(signal.SIGINT, self._signal_handler)
        # SIGTERM só funciona em Unix, mas tentamos configurar mesmo assim
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, self._signal_handler)

    def _signal_handler(self, signum: int, frame: Any) -> None:
        """Handler chamado quando um sinal de terminação é recebido."""
        signal_name = signal.Signals(signum).name
        self.shutdown_requested = True
        self.shutdown_reason = signal_name
        logger.warning(
            f"Sinal de terminação recebido: {signal_name}. Iniciando shutdown graceful...",
            signal=signal_name,
            action="graceful_shutdown_initiated",
        )

    def check(self) -> bool:
        """Verifica se shutdown foi solicitado. Usar em loops de processamento."""
        return self.shutdown_requested

    def should_continue(self) -> bool:
        """Retorna True se deve continuar processando."""
        return not self.shutdown_requested


# Instância global
shutdown_handler = GracefulShutdown()


# ============================================================================
# GERADOR DE DADOS FICTÍCIOS
# ============================================================================

class FakeDataGenerator:
    """Gera dados fictícios para simular dados "raspados" dos sites."""

    def __init__(self, locale: str = "pt_BR"):
        self.fake = Faker(locale)

    def generate_products(self, count: int = 10) -> list[dict]:
        """Gera lista de produtos fictícios (para sites de e-commerce)."""
        categories = ["Eletrônicos", "Livros", "Roupas", "Casa", "Esportes", "Jogos"]
        products = []

        for _ in range(count):
            products.append({
                "id": self.fake.uuid4()[:8],
                "name": self.fake.catch_phrase(),
                "price": round(random.uniform(19.99, 999.99), 2),
                "currency": "BRL",
                "category": random.choice(categories),
                "in_stock": random.choice([True, True, True, False]),
                "rating": round(random.uniform(1, 5), 1),
                "reviews_count": random.randint(0, 500),
                "scraped_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            })

        return products

    def generate_links(self, count: int = 8) -> list[dict]:
        """Gera lista de links fictícios (para sites de demo)."""
        links = []

        for _ in range(count):
            links.append({
                "id": self.fake.uuid4()[:8],
                "title": self.fake.sentence(nb_words=4),
                "url": self.fake.url(),
                "category": random.choice(["tutorial", "demo", "test", "example"]),
                "scraped_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            })

        return links


# ============================================================================
# BOT PRINCIPAL
# ============================================================================

class DummyValidationBot:
    """
    Bot de validação de infraestrutura com Chaos Mode.

    Este bot simula diferentes cenários de execução para testar:
    - Streaming de logs via WebSocket
    - Atualização de progresso em tempo real
    - Tratamento de erros pelo backend
    - Graceful shutdown (botão Parar)
    - Persistência de artefatos de saída
    """

    def __init__(self):
        self.profile = self._select_profile()
        self.target_sites = self._select_targets()
        self.data_generator = FakeDataGenerator()
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.output_manager = MaestroOutputManager(
            api_url=config.api_url,
            token=config.api_token,
            execution_id=config.execution_id,
            fallback_dir=config.output_dir
        )
        self.results: dict[str, Any] = {
            "execution_id": config.execution_id,
            "bot_id": config.bot_id,
            "profile": self.profile.value,
            "profile_description": self._get_profile_description(),
            "sites_visited": [],
            "data_extracted": [],
            "screenshots": [],
            "status": "pending",
            "started_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "finished_at": None,
            "error": None,
            "metrics": {
                "total_items_extracted": 0,
                "total_sites_visited": 0,
                "total_screenshots": 0,
            },
        }

    def _get_profile_description(self) -> str:
        """Retorna descrição do perfil selecionado."""
        descriptions = {
            ExecutionProfile.FAST: "Execução rápida (< 10s)",
            ExecutionProfile.SLOW: "Execução lenta com delays aleatórios",
            ExecutionProfile.FAILURE: "Simulação de falha crítica",
        }
        return descriptions.get(self.profile, "Desconhecido")

    def _select_profile(self) -> ExecutionProfile:
        """Seleciona perfil de execução baseado na config ou aleatoriamente."""
        profile_str = config.chaos_profile.lower()

        # Se especificado, usa o perfil definido
        if profile_str == "fast":
            selected = ExecutionProfile.FAST
        elif profile_str == "slow":
            selected = ExecutionProfile.SLOW
        elif profile_str == "failure":
            selected = ExecutionProfile.FAILURE
        else:
            # Modo aleatório (Chaos Mode)
            profiles = list(PROFILE_WEIGHTS.keys())
            weights = list(PROFILE_WEIGHTS.values())
            selected = random.choices(profiles, weights=weights, k=1)[0]

        logger.info(
            f"Perfil de execução selecionado: {selected.value.upper()}",
            profile=selected.value,
            profile_description=self._get_profile_description() if hasattr(self, 'profile') else "",
            action="profile_selected",
        )
        return selected

    def _select_targets(self) -> list[dict]:
        """Seleciona 2-3 sites aleatórios para visitar."""
        num_sites_str = config.num_sites.lower()

        if num_sites_str == "2":
            num_targets = 2
        elif num_sites_str == "3":
            num_targets = 3
        else:
            # Aleatório entre 2 e 3
            num_targets = random.randint(2, 3)

        selected = random.sample(TARGET_SITES, num_targets)

        logger.info(
            f"Sites selecionados para visita: {[s['name'] for s in selected]}",
            targets=[s["name"] for s in selected],
            target_count=num_targets,
            action="targets_selected",
        )
        return selected

    async def _simulate_slow_processing(self, step: str) -> None:
        """Simula processamento lento para o perfil SLOW."""
        if self.profile == ExecutionProfile.SLOW:
            delay = random.uniform(3, 8)
            logger.debug(
                f"[SLOW MODE] Simulando delay em '{step}': {delay:.1f}s",
                delay_seconds=round(delay, 1),
                step=step,
            )
            # Divide o delay em chunks menores para checar shutdown
            chunks = int(delay)
            for _ in range(chunks):
                if shutdown_handler.check():
                    return
                await asyncio.sleep(1)
            # Espera o restante
            await asyncio.sleep(delay - chunks)

    async def _visit_site(self, page: Page, site: dict, index: int, total: int) -> dict:
        """
        Visita um site e extrai dados simulados.

        Args:
            page: Página do Playwright
            site: Dicionário com informações do site
            index: Índice do site atual (0-based)
            total: Total de sites a visitar

        Returns:
            Dicionário com resultado da visita
        """
        site_name = site["name"]
        site_url = site["url"]

        # Calcula progresso base (reserva 10% início e 10% fim)
        progress_per_site = 80 // total
        progress_base = 10 + (index * progress_per_site)

        logger.progress(
            progress_base,
            "processing",
            f"Iniciando visita ao site: {site_name}",
            site=site_name,
            url=site_url,
            site_index=index + 1,
            site_total=total,
        )

        visit_result = {
            "site": site_name,
            "url": site_url,
            "status": "pending",
            "real_elements_found": 0,
            "data": [],
            "screenshot": None,
            "visited_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "error": None,
        }

        try:
            # Verifica shutdown antes de iniciar
            if shutdown_handler.check():
                raise InterruptedError("Shutdown solicitado pelo usuário")

            # Navega para o site
            logger.debug(f"Navegando para {site_url}...")
            await page.goto(site_url, timeout=30000, wait_until="domcontentloaded")

            # Simula lentidão se necessário (perfil SLOW)
            await self._simulate_slow_processing(f"loading_{site_name}")

            if shutdown_handler.check():
                raise InterruptedError("Shutdown solicitado pelo usuário")

            # Progresso: página carregada
            logger.progress(
                progress_base + (progress_per_site // 3),
                "processing",
                f"Página carregada: {site_name}",
                site=site_name,
            )

            # Captura screenshot (se habilitado)
            if config.generate_screenshots:
                screenshot_name = f"screenshot_{site_name.lower().replace(' ', '_')}.png"
                screenshot_path = config.output_dir / screenshot_name
                await page.screenshot(path=str(screenshot_path))
                visit_result["screenshot"] = screenshot_name
                self.results["screenshots"].append(screenshot_name)

                logger.info(
                    f"Screenshot capturado: {screenshot_name}",
                    site=site_name,
                    screenshot=screenshot_name,
                )

            # Simula extração de dados
            await self._simulate_slow_processing(f"extracting_{site_name}")

            if shutdown_handler.check():
                raise InterruptedError("Shutdown solicitado pelo usuário")

            # Tenta extrair elementos reais (para parecer autêntico)
            try:
                elements = await page.query_selector_all(site["selector"])
                visit_result["real_elements_found"] = len(elements)
            except Exception:
                visit_result["real_elements_found"] = 0

            # Gera dados fictícios baseado no tipo do site
            num_items = random.randint(5, 15)
            if site["type"] == "ecommerce":
                fake_data = self.data_generator.generate_products(num_items)
            else:
                fake_data = self.data_generator.generate_links(num_items)

            visit_result["data"] = fake_data

            # Registra cada item extraido como output de negocio
            for item in fake_data:
                self.output_manager.registrar(
                    item_type="produto" if site["type"] == "ecommerce" else "link",
                    status="sucesso",
                    item_id=item.get("id"),
                    payload={"source": site_name, "name": item.get("name") or item.get("title")},
                    valor=item.get("price")
                )

            # *** PERFIL FAILURE: simula erro aleatório ***
            if self.profile == ExecutionProfile.FAILURE:
                # 50% de chance de erro em cada site
                if random.random() < 0.5:
                    error_messages = [
                        f"Timeout ao processar elementos em {site_name}",
                        f"Seletor '{site['selector']}' não encontrado",
                        f"Erro de conexão durante extração de dados",
                        f"Elemento não interativo: {site['selector']}",
                    ]
                    raise RuntimeError(random.choice(error_messages))

            # Sucesso
            visit_result["status"] = "success"

            # Registra output de negocio para o site
            self.output_manager.registrar(
                item_type="site",
                status="sucesso",
                item_id=site_name,
                mensagem=f"Site visitado: {len(fake_data)} itens extraidos",
                payload={"url": site_url, "items": len(fake_data), "screenshot": visit_result.get("screenshot")},
                valor=float(len(fake_data))
            )

            logger.progress(
                progress_base + progress_per_site,
                "processing",
                f"Extração concluída: {site_name} ({len(fake_data)} itens)",
                site=site_name,
                items_found=visit_result["real_elements_found"],
                items_generated=len(fake_data),
            )

            return visit_result

        except InterruptedError:
            visit_result["status"] = "cancelled"
            visit_result["error"] = "Execução cancelada pelo usuário"

            # Registra output de negocio para cancelamento
            self.output_manager.registrar(
                item_type="site",
                status="ignorado",
                item_id=site_name,
                mensagem="Visita cancelada pelo usuario"
            )
            raise

        except Exception as e:
            visit_result["status"] = "error"
            visit_result["error"] = str(e)

            # Registra output de negocio para erro
            self.output_manager.registrar(
                item_type="site",
                status="erro",
                item_id=site_name,
                mensagem=str(e)[:500],
                payload={"url": site_url, "error_type": type(e).__name__}
            )

            logger.error(
                f"Erro ao processar {site_name}: {str(e)}",
                site=site_name,
                error=str(e),
                error_type=type(e).__name__,
            )

            return visit_result

    async def run(self) -> dict:
        """
        Executa o bot com o perfil selecionado.

        Returns:
            Dicionário com resultados da execução
        """
        logger.progress(0, "starting", "Inicializando seduc-test-bot-maestro...")

        logger.info(
            "Configuração do bot",
            execution_id=config.execution_id,
            profile=self.profile.value,
            num_sites=len(self.target_sites),
            debug_mode=config.debug_mode,
            generate_screenshots=config.generate_screenshots,
        )

        try:
            # Cria diretório de output
            config.output_dir.mkdir(parents=True, exist_ok=True)
            logger.debug(f"Diretório de output: {config.output_dir}")

            logger.progress(5, "starting", "Iniciando navegador Playwright...")

            async with async_playwright() as p:
                # Lança navegador headless
                self.browser = await p.chromium.launch(
                    headless=True,
                    args=[
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                        "--disable-gpu",
                    ],
                )

                self.context = await self.browser.new_context(
                    viewport={"width": 1280, "height": 720},
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 DummyValidationBot/1.0",
                )

                page = await self.context.new_page()

                logger.progress(10, "processing", "Navegador pronto. Iniciando visitas aos sites...")

                # Visita cada site
                total_sites = len(self.target_sites)
                for i, site in enumerate(self.target_sites):
                    # Verifica shutdown antes de cada site
                    if shutdown_handler.check():
                        logger.warning(
                            f"Execução interrompida antes do site {site['name']}",
                            reason=shutdown_handler.shutdown_reason,
                            sites_completed=i,
                            sites_total=total_sites,
                        )
                        self.results["status"] = "cancelled"
                        self.results["error"] = f"Cancelado via {shutdown_handler.shutdown_reason}"
                        break

                    result = await self._visit_site(page, site, i, total_sites)
                    self.results["sites_visited"].append(result)

                    if result.get("data"):
                        self.results["data_extracted"].extend(result["data"])

                # Fecha contexto e browser
                await self.context.close()
                await self.browser.close()

            # *** PERFIL FAILURE: erro final aleatório ***
            if self.profile == ExecutionProfile.FAILURE and self.results["status"] != "cancelled":
                # 30% de chance de erro na finalização
                if random.random() < 0.3:
                    raise RuntimeError("Erro crítico simulado na finalização do processamento")

            # Marca como sucesso se não foi cancelado
            if self.results["status"] != "cancelled":
                self.results["status"] = "success"

            logger.progress(90, "finalizing", "Gerando artefatos de saída...")

            # Flush de outputs de negocio
            self.output_manager.flush()
            output_stats = self.output_manager.get_stats()
            logger.info("Estatisticas de outputs", stats=output_stats)

            # Salva artefatos
            await self._save_artifacts()

            # Progresso final
            final_status = "completed" if self.results["status"] == "success" else self.results["status"]
            logger.progress(
                100,
                final_status,
                f"Execução finalizada: {self.results['status'].upper()}",
            )

        except InterruptedError:
            self.results["status"] = "cancelled"
            self.results["error"] = "Execução cancelada pelo usuário"
            logger.warning("Bot encerrado de forma limpa após cancelamento do usuário")

        except Exception as e:
            self.results["status"] = "error"
            self.results["error"] = str(e)
            logger.critical(
                f"Erro durante execução: {str(e)}",
                error=str(e),
                error_type=type(e).__name__,
            )

        finally:
            self.results["finished_at"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")

            # Atualiza métricas
            self.results["metrics"]["total_items_extracted"] = len(self.results["data_extracted"])
            self.results["metrics"]["total_sites_visited"] = len(self.results["sites_visited"])
            self.results["metrics"]["total_screenshots"] = len(self.results["screenshots"])

            # Flush final de outputs e adiciona stats ao resultado
            self.results["metrics"]["business_outputs"] = self.output_manager.get_stats()
            try:
                self.output_manager.flush()
            except Exception as e:
                logger.warning(f"Erro no flush final: {e}")

            # Log final com resumo
            duration = round(time.time() - logger.start_time, 2)
            logger.info(
                "Execução finalizada",
                status=self.results["status"],
                profile=self.profile.value,
                sites_visited=self.results["metrics"]["total_sites_visited"],
                items_extracted=self.results["metrics"]["total_items_extracted"],
                screenshots=self.results["metrics"]["total_screenshots"],
                duration_seconds=duration,
                error=self.results.get("error"),
            )

        return self.results

    async def _save_artifacts(self) -> None:
        """Salva artefatos de saída (JSON com dados extraídos e relatório)."""
        # 1. Salva dados extraídos (output_data.json)
        output_file = config.output_dir / "output_data.json"
        output_data = {
            "extracted_items": self.results["data_extracted"],
            "total_count": len(self.results["data_extracted"]),
            "sources": [s["name"] for s in self.target_sites],
            "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "execution_id": config.execution_id,
        }

        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(output_data, f, indent=2, ensure_ascii=False)

        logger.info(
            f"Dados salvos: {output_file.name}",
            file=str(output_file),
            items_count=len(self.results["data_extracted"]),
        )

        # 2. Salva relatório de execução (execution_report.json)
        report_file = config.output_dir / "execution_report.json"

        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(self.results, f, indent=2, ensure_ascii=False)

        logger.info(
            f"Relatório salvo: {report_file.name}",
            file=str(report_file),
        )


# ============================================================================
# ENTRY POINT
# ============================================================================

async def main() -> int:
    """
    Função principal do bot.

    Returns:
        Código de saída (0=sucesso, 1=erro, 130=SIGINT, 143=SIGTERM)
    """
    logger.info(
        "=" * 50,
    )
    logger.info(
        "seduc-test-bot-maestro v1.0.0",
        version="1.0.0",
        python_version=sys.version.split()[0],
        action="bot_started",
    )
    logger.info(
        f"Execution ID: {config.execution_id}",
    )
    logger.info(
        "=" * 50,
    )

    bot = DummyValidationBot()
    results = await bot.run()

    # Retorna código de saída apropriado
    if results["status"] == "success":
        return 0
    elif results["status"] == "cancelled":
        return 130 if shutdown_handler.shutdown_reason == "SIGINT" else 143
    else:
        return 1


if __name__ == "__main__":
    try:
        exit_code = asyncio.run(main())
        sys.exit(exit_code)
    except KeyboardInterrupt:
        logger.warning("Execução interrompida via Ctrl+C (KeyboardInterrupt)")
        sys.exit(130)
    except Exception as e:
        logger.critical(f"Erro fatal não tratado: {str(e)}")
        sys.exit(1)
# --- ARQUIVO: app/main.py ---
# Ponto de entrada: Configura o App e inclui as rotas

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from dotenv import load_dotenv
import logging
import os
import hashlib
import json
import shutil

# Carrega variáveis do .env
load_dotenv()

# Garante que os logs de app (logger.info/warning/...) apareçam no stdout do Railway.
# Sem isso, o root logger fica sem handler sob o uvicorn e o output some.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

from .routes import router  # Importa as rotas do arquivo routes.py
from .routes_extras import router as router_extras  # Importa rotas extras
from .routes_documentos import router as router_documentos  # Importa rotas de documentos
from .routes_disponibilidade import router as router_disponibilidade  # Rotas de disponibilidade on-demand
from .routes_relatorio import router as router_relatorio  # Rotas de relatório de ganhos
from .routes_servicos import router as router_servicos  # Rotas de gerenciamento de serviços
from .routes_pagamentos import router as router_pagamentos  # Rotas de pagamentos
from .routes_saques import router as router_saques  # 💰 Rotas de saques e transferências
from .routes_mensalidade import router as router_mensalidade  # 💵 Rotas de mensalidade progressiva
from .routes_freelancer import router as router_freelancer  # Rotas de freelancers (BarberMovie)
from .routes_cadeiras import router as router_cadeiras  # Rotas de cadeiras (BarberMovie)
from .routes_assinaturas import router as router_assinaturas  # Rotas de assinaturas por cadeira
from .routes_avaliacoes import router as router_avaliacoes  # Rotas de avaliações (BarberMovie)
from .routes_admin_avaliacoes import router as router_admin_avaliacoes  # 🛡️ Gerenciamento admin de avaliações
from .routes_barbearias import router as router_barbearias  # Rotas de barbearias com filtro de proximidade
from .routes_notificacoes import router as router_notificacoes  # 🔴 Rotas de notificações
from .routes_precos import router as router_precos  # 🔴 Rotas de preços customizados
from .routes_analytics import router as router_analytics  # 🔴 Rotas de analytics e avaliações
from .admin_routes import router as router_admin  # Dashboard web do admin
from .routes_suporte import router_usuario as router_suporte_usuario, router_admin as router_suporte_admin  # 💬 Chat de suporte
from .routes_vaga_chat import router as router_vaga_chat  # 💬 Chat privado da vaga de cadeira
from .estatisticas_download import (  # 📈 Estatísticas de downloads (painel ADM)
    registrar_download_iniciado,
    router_admin as router_estat_download_admin,
    router_publico as router_estat_download,
)
from .central_notificacoes import router as router_central_notificacoes  # 📣 Central de Notificações do ADM
from .routes_legais import router as router_legais  # Rotas de termos e privacidade
from .routes_fixes import router as router_fixes  # Rotas de correções (email verification, cadeiras, avaliacoes)
from .routes_aprovacoes import router as router_aprovacoes  # Rotas de aprovação bidirecional
from .routes_freelancer_status import router as router_freelancer_status  # Sistema de status freelancer (OFFLINE/ONLINE/PRESENTE)
from .routes_geo_checkin import router as router_geo_checkin  # Sistema de check-in automático por geolocalização
from .routes_assinatura import router as router_assinatura  # 💰 Cálculo de mensalidades e gerenciamento de assinaturas
from .routes_transacoes import router as router_transacoes  # 💰 Rastreamento financeiro (Cortes, Transações, Assinaturas)
from .routes_firebase import router as router_firebase  # 🔔 Gerenciamento de Firebase Cloud Messaging (FCM tokens)
from .routes_on_demand import router as router_on_demand  # 📍 Sistema On-Demand com geolocalização (estilo Uber)
from .routes_pagamento_perfis import router as router_pagamento_perfis  # 💳 Conta do barbeiro e split admin
from .routes_senha import router as router_senha  # 🔑 Reset de senha
from .routes_visibilidade import router as router_visibilidade  # 👁️ Camada de visibilidade do ecossistema local (somente leitura)
from .routes_interesse import router as router_interesse  # 👀 Interesse de clientes (perfil de barbearia sem cadeira disponivel)
from .routes_alteracao_servico import router as router_alteracao_servico  # ✂️ Alteração de serviço pelo freelancer (confirmada pelo cliente)
from .routes_cobrancas import router as router_cobrancas  # 💠 Cobranças Pix (Mercado Pago)
from .verificacao_email import router as router_verificacao_email  # 📧 Código de verificação de e-mail no cadastro
from .routes_cadastro import router as router_cadastro  # 📝 Cadastro rápido (e-mail + senha) e completar perfil
from .routes_termos import router as router_termos  # 📜 Termos de Uso / Privacidade: aceite obrigatório
from .termos.middleware import ExigirAceiteTermosMiddleware
from .realtime import realtime_manager
from .pagamento_diario import loop_pagamento_diario
import asyncio
from .database import Base, engine, init_db
from . import conexoes_diaria as _conexoes_diaria  # noqa: F401  (registra a saída da presença da diária)
from sqlalchemy import text
from starlette.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import pathlib

# Evento de lifespan
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    init_db()
    # Fechamento diário (21:00) e bloqueio por pagamento vencido (22:00), horário de São Paulo
    tarefa_pagamento_diario = asyncio.create_task(loop_pagamento_diario())
    yield
    # Shutdown
    tarefa_pagamento_diario.cancel()

app = FastAPI(
    title="BarberMove API", 
    lifespan=lifespan,
)

# Configuração CORS - Lê do .env
origins_env = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://localhost:5174,http://localhost:5175")
cors_origins = [o.strip() for o in origins_env.split(",") if o and o.strip()]

# Origens do app mobile (Capacitor) para evitar bloqueio CORS no APK.
# Aceite obrigatório dos Termos/Privacidade. Registrado ANTES do CORS para ficar por dentro
# dele: a resposta 428 também precisa dos cabeçalhos CORS (app Capacitor tem outra origem).
app.add_middleware(ExigirAceiteTermosMiddleware)

mobile_origins = [
    "http://localhost",
    "https://localhost",
    "capacitor://localhost",
    "ionic://localhost",
]

for origin in mobile_origins:
    if origin not in cors_origins:
        cors_origins.append(origin)

# Permite modo de desenvolvimento com CORS aberto definindo DEBUG_ALLOW_ALL_CORS=1
from .seguranca import _em_producao  # noqa: E402

# Nunca vale em produção, mesmo que a variável fique ligada por engano.
if os.getenv("DEBUG_ALLOW_ALL_CORS", "0") == "1" and not _em_producao():
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
else:
    # Segurança: em produção só as origens exatas (ALLOWED_ORIGINS + app Capacitor).
    # IPs de rede local valem apenas fora do Railway (dev/teste em celular na mesma rede).
    # Removido *.loca.lt: túnel público onde qualquer pessoa cria um subdomínio.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_origin_regex=None if _em_producao() else r"https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[0-1])\.\d+\.\d+)(:\d+)?$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# Inclui todas as rotas definidas em routes.py
app.include_router(router, prefix="/api/v1")
app.include_router(router_extras, prefix="/api/v1")
app.include_router(router_documentos, prefix="/api/v1/documentos")
app.include_router(router_disponibilidade, prefix="/api/v1")
app.include_router(router_relatorio, prefix="/api/v1")
app.include_router(router_servicos, prefix="/api/v1")
app.include_router(router_pagamentos, prefix="/api/v1")
app.include_router(router_saques, prefix="/api/v1")  # 💰 Saques e transferências
app.include_router(router_mensalidade)  # 💵 Mensalidade progressiva
# Novas rotas BarberMovie
app.include_router(router_freelancer)
app.include_router(router_cadeiras)
app.include_router(router_assinaturas, prefix="/api/v1")  # Assinaturas por cadeira
app.include_router(router_avaliacoes)
app.include_router(router_barbearias)
app.include_router(router_notificacoes)  # 🔴 Notificações
app.include_router(router_precos)  # 🔴 Preços customizados
app.include_router(router_analytics)  # 🔴 Analytics
app.include_router(router_admin)  # Dashboard admin web
app.include_router(router_fixes, prefix="/api/v1")  # Rotas de correções
app.include_router(router_aprovacoes, prefix="/api/v1")  # Aprovações bidirecional
app.include_router(router_freelancer_status)  # Sistema de status freelancer
app.include_router(router_geo_checkin)  # 📍 Check-in automático por geolocalização
app.include_router(router_assinatura)  # 💰 Assinatura e cálculo de mensalidades
app.include_router(router_transacoes)  # 💰 Rastreamento financeiro
app.include_router(router_firebase)  # 🔔 Firebase Cloud Messaging
app.include_router(router_on_demand)  # 📍 On-Demand com geolocalização
app.include_router(router_admin_avaliacoes)  # 🛡️ Gerenciamento admin de avaliações e bloqueios
app.include_router(router_pagamento_perfis)  # 💳 Configurações de pagamento
app.include_router(router_senha)  # 🔑 Reset de senha
from .sessoes import router as router_sessoes  # noqa: E402
app.include_router(router_sessoes)  # 🔐 Refresh token (rotação) e logout
from .routes_conta import router as router_conta  # noqa: E402
app.include_router(router_conta)  # 🗑️ LGPD: exclusão da conta pelo usuário
app.include_router(router_visibilidade)  # 👁️ Visibilidade do ecossistema local (freelancer vê barbearias / dono vê freelancers)
app.include_router(router_cobrancas)  # 💠 Cobranças Pix (Mercado Pago)
app.include_router(router_verificacao_email)  # 📧 Código de verificação de e-mail no cadastro
app.include_router(router_cadastro)  # 📝 Cadastro rápido e completar perfil
app.include_router(router_termos)  # 📜 Termos de Uso / Privacidade
app.include_router(router_interesse)  # 👀 Interesse de clientes em atendimento (agregado, via sino de notificações)
app.include_router(router_alteracao_servico)  # ✂️ Alteração de serviço (freelancer pede, cliente confirma)
app.include_router(router_suporte_usuario)  # 💬 Chat de suporte: conversa do usuário com o ADM
app.include_router(router_suporte_admin)  # 💬 Chat de suporte: setores e respostas no painel ADM
app.include_router(router_vaga_chat)  # 💬 Chat privado da vaga: dono e freelancer escolhido
app.include_router(router_estat_download)  # 📈 Eventos de download do site /baixar e 1ª abertura do app
app.include_router(router_estat_download_admin)  # 📈 ESTATÍSTICAS DE DOWNLOADS no painel ADM
app.include_router(router_central_notificacoes)  # 📣 CENTRAL DE NOTIFICAÇÕES: ADM envia aviso a um público inteiro
# Rotas legais (Termos e Privacidade)
app.include_router(router_legais, prefix="/api/v1")

# Diretorio de distribuicao de APKs (configuravel por variavel de ambiente).
# Padrão APK_PRONTO: "barbermove" publicaria o código-fonte e arquivos locais do app.
apk_download_dir = pathlib.Path(os.getenv("APK_DOWNLOAD_DIR", "APK_PRONTO"))
if not apk_download_dir.is_absolute():
    apk_download_dir = pathlib.Path.cwd() / apk_download_dir
apk_download_dir = apk_download_dir.resolve()
apk_download_dir.mkdir(parents=True, exist_ok=True)

# Rota principal para download e alias legado para manter compatibilidade.
app.mount("/downloads", StaticFiles(directory=str(apk_download_dir)), name="downloads")
app.mount("/download", StaticFiles(directory=str(apk_download_dir)), name="download")

# Monta uploads de imagens (perfil, portfólio, etc.)
uploads_dir = pathlib.Path("uploads")
uploads_dir.mkdir(parents=True, exist_ok=True)


# Documentos (RG/CNH/selfie) não são públicos: precisa vir ANTES do mount de /uploads.
# O ADM abre por link assinado em /api/v1/documentos/arquivo/{nome}.
@app.api_route("/uploads/documentos/{caminho:path}", methods=["GET", "HEAD"], include_in_schema=False)
def _bloquear_documentos_publicos(caminho: str):
    raise HTTPException(status_code=404, detail="Not Found")


app.mount("/uploads", StaticFiles(directory=str(uploads_dir)), name="uploads")

def _identificar_socket(websocket: WebSocket, msg: str) -> None:
    """{tipo:'auth', token} -> associa o socket ao usuario, para nao alerta-lo das proprias acoes."""
    try:
        dados = json.loads(msg)
        if not isinstance(dados, dict) or dados.get("tipo") != "auth" or not dados.get("token"):
            return
        from jose import jwt
        from .routes import SECRET_KEY, ALGORITHM
        payload = jwt.decode(dados["token"], SECRET_KEY, algorithms=[ALGORITHM])
        realtime_manager.identificar(websocket, int(payload.get("sub")))
    except Exception:
        return


# WebSocket simples para notificacoes (evita 403 quando o front conecta)
# Aceita também o caminho proxied usado pelo Vite/ngrok (`/proxy/ws/notificacoes`).
@app.websocket("/proxy/ws/notificacoes")
@app.websocket("/ws/notificacoes")
async def websocket_notificacoes(websocket: WebSocket):
    await realtime_manager.connect(websocket)
    try:
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_text("pong")
            else:
                _identificar_socket(websocket, msg)
    except WebSocketDisconnect:
        realtime_manager.disconnect(websocket)
    except Exception:
        realtime_manager.disconnect(websocket)
        try:
            await websocket.close()
        except Exception:
            pass

def _list_apk_files() -> list[pathlib.Path]:
    if not apk_download_dir.exists() or not apk_download_dir.is_dir():
        return []
    return [
        file_path
        for file_path in apk_download_dir.iterdir()
        if file_path.is_file() and file_path.suffix.lower() == ".apk"
    ]


def _ensure_versioned_apk_alias() -> None:
    """Garante um alias por versão (ex.: BarberMove-1.5.apk) para facilitar download sem cache."""
    try:
        base_apk = apk_download_dir / "BarberMove.apk"
        metadata_path = apk_download_dir / "latest.json"
        if not base_apk.exists() or not metadata_path.exists():
            return

        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        version_name = str(metadata.get("versionName") or "").strip()
        if not version_name:
            return

        safe_version = "".join(ch for ch in version_name if ch.isalnum() or ch in {".", "-", "_"}).strip("._-")
        if not safe_version:
            return

        alias_path = apk_download_dir / f"BarberMove-{safe_version}.apk"
        # Atualiza alias sempre que o APK principal mudar.
        if alias_path.exists():
            base_stat = base_apk.stat()
            alias_stat = alias_path.stat()
            if alias_stat.st_size == base_stat.st_size and int(alias_stat.st_mtime) >= int(base_stat.st_mtime):
                return

        shutil.copy2(base_apk, alias_path)
    except Exception:
        # Se falhar, seguimos com o APK principal para nao interromper a API.
        return


def _resolve_apk_file(filename: str) -> pathlib.Path:
    file_path = (apk_download_dir / filename).resolve()

    # Bloqueia path traversal para fora do diretorio de distribuicao.
    if file_path != apk_download_dir and apk_download_dir not in file_path.parents:
        raise HTTPException(status_code=400, detail="Nome de arquivo invalido")

    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Arquivo nao encontrado")

    if file_path.suffix.lower() != ".apk":
        raise HTTPException(status_code=400, detail="Somente arquivos .apk sao permitidos")

    return file_path


# Endpoint dedicado para baixar APK com cabecalho correto.
def _pick_latest_apk(apks: list[pathlib.Path]) -> pathlib.Path | None:
    if not apks:
        return None

    # Sempre prioriza o artefato oficial de distribuição.
    oficial = [f for f in apks if f.name == "BarberMove.apk"]
    if oficial:
        return oficial[0]

    return max(apks, key=lambda file_path: file_path.stat().st_mtime)


@app.get("/apk/latest")
def download_latest_apk(request: Request):
    apks = _list_apk_files()
    if not apks:
        raise HTTPException(status_code=404, detail="Nenhum APK disponivel")

    latest = _pick_latest_apk(apks)
    if latest is None:
        raise HTTPException(status_code=404, detail="Nenhum APK disponivel")
    # Link do site /baixar: conta "download iniciado" (atualizações do app usam /apk/{arquivo}).
    registrar_download_iniciado(request)
    return FileResponse(
        str(latest),
        media_type="application/vnd.android.package-archive",
        filename=latest.name,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@app.get("/apk/info")
def apk_info():
    _ensure_versioned_apk_alias()
    apks = _list_apk_files()
    api_url = os.getenv("API_URL", "").rstrip("/")
    metadata_path = apk_download_dir / "latest.json"
    latest_metadata = {}

    if metadata_path.exists():
        try:
            latest_metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except Exception:
            latest_metadata = {}

    if not apks:
        return {
            "status": "empty",
            "apk_dir": str(apk_download_dir),
            "downloads_path": "/downloads",
            "latest_endpoint": "/apk/latest",
            "message": "Nenhum APK publicado",
        }

    latest = _pick_latest_apk(apks)
    if latest is None:
        return {
            "status": "empty",
            "apk_dir": str(apk_download_dir),
            "downloads_path": "/downloads",
            "latest_endpoint": "/apk/latest",
            "message": "Nenhum APK publicado",
        }
    latest_stat = latest.stat()
    latest_endpoint = f"/apk/{latest.name}"
    latest_url = f"{api_url}{latest_endpoint}" if api_url else latest_endpoint
    static_download_url = f"{api_url}/downloads/{latest.name}" if api_url else f"/downloads/{latest.name}"
    download_url = latest_url

    # Assinatura simples para detectar nova versao no app mesmo com nome fixo (app-release.apk).
    signature_base = f"{latest.name}:{int(latest_stat.st_mtime)}:{latest_stat.st_size}"
    latest_signature = hashlib.sha256(signature_base.encode("utf-8")).hexdigest()

    return {
        "status": "ok",
        "apk_dir": str(apk_download_dir),
        "downloads_path": "/downloads",
        "latest_filename": latest.name,
        "latest_version_code": latest_metadata.get("versionCode"),
        "latest_version_name": latest_metadata.get("versionName"),
        "latest_size_bytes": latest_stat.st_size,
        "latest_mtime_epoch": int(latest_stat.st_mtime),
        "latest_signature": latest_signature,
        "latest_endpoint": latest_endpoint,
        "latest_url": latest_url,
        "download_url": download_url,
        "static_download_url": static_download_url,
    }


@app.get("/apk/{filename}")
def download_apk(filename: str):
    file_path = _resolve_apk_file(filename)
    return FileResponse(
        str(file_path),
        media_type="application/vnd.android.package-archive",
        filename=file_path.name,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )

_INDEX_NO_CACHE_HEADERS = {
    "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}


@app.get("/")
def read_root():
    # Se a SPA foi construída e copiada para `app/static`, sirva o index.html
    # Sem Cache-Control, o WebView do app (Android) fica livre pra decidir
    # sozinho quando revalidar - na pratica, prende usuarios num bundle JS
    # antigo por horas mesmo apos um deploy novo. index.html forca sempre
    # revalidar; os assets JS/CSS com hash no nome continuam com cache livre.
    try:
        index_path = spa_dir / "index.html"
        if index_path.exists():
            return FileResponse(str(index_path), media_type="text/html", headers=_INDEX_NO_CACHE_HEADERS)
        # Fallback: verifica caminho relativo ao cwd (caso uvicorn tenha mudado o cwd)
        alt = pathlib.Path.cwd() / "app" / "static" / "index.html"
        if alt.exists():
            return FileResponse(str(alt), media_type="text/html", headers=_INDEX_NO_CACHE_HEADERS)
    except Exception:
        pass

    return {"status": "BarberMove API Online", "docs": "/docs"}


@app.api_route("/baixar", methods=["GET", "HEAD"], include_in_schema=False)
def pagina_baixar_app():
    # Site publico de download. Fica fora de `/` porque o app Android abre a raiz
    # no WebView, e fora de app/static porque o build do frontend sobrescreve a pasta.
    pagina = pathlib.Path(__file__).resolve().parent / "site" / "baixar.html"
    return FileResponse(str(pagina), media_type="text/html", headers=_INDEX_NO_CACHE_HEADERS)


# Páginas institucionais do site. Lista fechada: o nome na URL nunca vira caminho de arquivo.
_ARQUIVOS_SITE = {
    "freelancer": ("freelancer.html", "text/html"),
    "proprietario": ("proprietario.html", "text/html"),
    "financeiro": ("financeiro.html", "text/html"),
    "perguntas": ("perguntas.html", "text/html"),
    "site.css": ("site.css", "text/css"),
}


@app.api_route("/baixar/{pagina}", methods=["GET", "HEAD"], include_in_schema=False)
def pagina_site_institucional(pagina: str):
    arquivo = _ARQUIVOS_SITE.get(pagina)
    if not arquivo:
        raise HTTPException(status_code=404, detail="Not Found")
    nome, media_type = arquivo
    caminho = pathlib.Path(__file__).resolve().parent / "site" / nome
    return FileResponse(str(caminho), media_type=media_type, headers=_INDEX_NO_CACHE_HEADERS)


def _tipo_arquivo_sem_cache(filename: str) -> str:
    if filename.endswith(".js"):
        return "text/javascript"
    if filename.endswith(".json"):
        return "application/json"  # versao-app.json: o app consulta para saber se há atualização
    return "application/manifest+json"


@app.get("/sw.js")
@app.get("/registerSW.js")
@app.get("/manifest.webmanifest")
@app.get("/versao-app.json")
def read_pwa_no_cache_file(request: Request):
    # Mesma logica do index.html: esses arquivos tem nome fixo entre builds
    # (diferente dos assets com hash), entao um Cache-Control ausente deixa o
    # WebView do app livre pra guardar a versao antiga indefinidamente e nunca
    # descobrir que existe um service worker novo pra instalar.
    filename = request.url.path.lstrip("/")
    try:
        file_path = spa_dir / filename
        if file_path.exists():
            media_type = _tipo_arquivo_sem_cache(filename)
            return FileResponse(str(file_path), media_type=media_type, headers=_INDEX_NO_CACHE_HEADERS)
        alt = pathlib.Path.cwd() / "app" / "static" / filename
        if alt.exists():
            media_type = _tipo_arquivo_sem_cache(filename)
            return FileResponse(str(alt), media_type=media_type, headers=_INDEX_NO_CACHE_HEADERS)
    except Exception:
        pass
    raise HTTPException(status_code=404, detail="Not found")


@app.get("/health")
def healthcheck_root():
    db_status = "ok"
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        db_status = "degraded"

    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "service": "barbermove-api",
        "database": db_status,
    }


@app.get("/api/health")
def healthcheck_api():
    return healthcheck_root()

# Para rodar o servidor:
# uvicorn app.main:app# Reload trigger: 2026-02-26 22:11:06

# Serve arquivos estáticos do frontend (build Vite em barbermove/dist copiadas para app/static)
spa_dir = pathlib.Path("app") / "static"
if spa_dir.exists():
    # Monta o diretório estático na raiz. Como as rotas da API já foram registradas
    # acima, elas têm precedência; este mount atua como fallback para a SPA.
    app.mount("/", StaticFiles(directory=str(spa_dir), html=True), name="spa")
    # Alias compatível: expõe também em /static para requests legadas que usem
    # /static/index.html ou caminhos com /static/asset.js
    app.mount("/static", StaticFiles(directory=str(spa_dir), html=True), name="spa_static")


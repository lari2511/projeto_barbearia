"""
Estatísticas de download do BarberMove (painel ADM → ESTATÍSTICAS DE DOWNLOADS).

Independente do resto do sistema: só grava em `eventos_download` e nunca bloqueia nada.

Como cada número nasce (sem misturar uns com os outros):
- acesso_pagina:         a página /baixar avisou que abriu (JS). Não é download.
- clique_download:       a pessoa tocou num botão "Baixar para Android" (JS, sendBeacon).
- download_iniciado:     o SERVIDOR começou a entregar o APK por /apk/latest (link do site).
                         As atualizações do app usam /apk/{arquivo} e não entram aqui.
- instalacao_confirmada: o app instalado abriu pela 1ª vez no aparelho (APK: app nativo;
                         PWA: evento `appinstalled` ou 1ª abertura na tela de início do iPhone).
                         Download sozinho NUNCA vira instalação.

Duplicidade: `chave_dedup` única por tipo + visitante + dia de São Paulo (instalação: por aparelho).
LGPD: não guarda IP, e-mail nem usuário; o visitante é um HMAC não reversível.
"""

import hashlib
import hmac
import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.limite_requisicoes import ip_do_cliente, registrar_tentativa
from app.admin_routes import verificar_somente_admin
from app.models import EventoDownload
from app.pagamento_diario import _utc_naive, agora_sp
from app.seguranca import SECRET_KEY

logger = logging.getLogger(__name__)

TIPOS = ("acesso_pagina", "clique_download", "download_iniciado", "instalacao_confirmada")
# O navegador só pode informar estes; download_iniciado é registrado pelo próprio servidor.
TIPOS_DO_NAVEGADOR = ("acesso_pagina", "clique_download", "instalacao_confirmada")
ORIGENS = ("grupo", "marketplace", "redes_sociais", "link_direto", "outros")
PLATAFORMAS = ("android", "iphone", "computador", "outro")
MEIOS_INSTALACAO = ("apk", "pwa")

_VISITANTE_OK = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_ROBO = re.compile(r"bot|crawl|spider|slurp|facebookexternalhit|whatsapp|telegrambot|preview|curl|wget|python-requests|headless", re.I)

# Palavra do link (?origem=... ou utm_source=...) → origem.
_ORIGEM_POR_PALAVRA = {
    "grupo": "grupo", "grupos": "grupo", "whatsapp": "grupo", "wpp": "grupo", "zap": "grupo",
    "telegram": "grupo",
    "marketplace": "marketplace", "mkt": "marketplace", "olx": "marketplace",
    "redes_sociais": "redes_sociais", "redes": "redes_sociais", "social": "redes_sociais",
    "facebook": "redes_sociais", "fb": "redes_sociais", "instagram": "redes_sociais", "ig": "redes_sociais",
    "tiktok": "redes_sociais", "youtube": "redes_sociais", "yt": "redes_sociais", "kwai": "redes_sociais",
    "twitter": "redes_sociais", "x": "redes_sociais", "linkedin": "redes_sociais", "threads": "redes_sociais",
    "direto": "link_direto", "link_direto": "link_direto",
}
# Site de onde a pessoa veio (document.referrer) → origem, quando o link não diz.
_ORIGEM_POR_SITE = (
    (("whatsapp.com", "wa.me", "telegram.org", "t.me"), "grupo"),
    (("facebook.com", "fb.com", "fb.me", "instagram.com", "tiktok.com", "youtube.com", "youtu.be",
      "kwai.com", "t.co", "twitter.com", "x.com", "linkedin.com", "lnkd.in", "threads.net"), "redes_sociais"),
)


# ---------------------------------------------------------------------------
# Classificação (sem dado pessoal)
# ---------------------------------------------------------------------------
def classificar_origem(origem_link: Optional[str], site_anterior: Optional[str]) -> str:
    palavra = (origem_link or "").strip().lower()[:40]
    if palavra:
        if "marketplace" in palavra:  # ex.: facebook_marketplace
            return "marketplace"
        return _ORIGEM_POR_PALAVRA.get(palavra, "outros")

    host = (site_anterior or "").strip().lower()[:200]
    if "://" in host:
        host = urlparse(host).hostname or ""
    host = host.split("/")[0].split(":")[0]
    if not host:
        return "link_direto"
    for dominios, origem in _ORIGEM_POR_SITE:
        if any(host == d or host.endswith("." + d) for d in dominios):
            return origem
    return "outros"


def plataforma_do_navegador(user_agent: Optional[str]) -> str:
    ua = user_agent or ""
    if re.search(r"iPhone|iPad|iPod", ua):
        return "iphone"
    if "Android" in ua:
        return "android"
    if re.search(r"Windows|Macintosh|Linux|CrOS", ua):
        return "computador"
    return "outro"


def eh_robo(user_agent: Optional[str]) -> bool:
    return not user_agent or bool(_ROBO.search(user_agent))


def _hmac(texto: str) -> str:
    return hmac.new(SECRET_KEY.encode(), texto.encode(), hashlib.sha256).hexdigest()[:32]


def visitante_anonimo(request: Request, identificador: Optional[str], dia: date) -> str:
    """HMAC do identificador aleatório do navegador; sem ele, de IP+navegador daquele dia."""
    ident = (identificador or "").strip()
    if _VISITANTE_OK.match(ident):
        return _hmac("v:" + ident)
    return _hmac(f"f:{dia.isoformat()}:{ip_do_cliente(request)}:{request.headers.get('user-agent', '')[:300]}")


# ---------------------------------------------------------------------------
# Gravação
# ---------------------------------------------------------------------------
def registrar_evento(
    db: Session, request: Request, tipo: str, *, identificador: Optional[str] = None,
    origem_link: Optional[str] = None, site_anterior: Optional[str] = None, meio: Optional[str] = None,
) -> bool:
    """Grava um evento; devolve False quando já estava contado (duplicado) ou foi descartado."""
    if tipo not in TIPOS:
        return False
    ua = request.headers.get("user-agent", "")
    if eh_robo(ua):
        return False

    agora = agora_sp()
    dia = agora.date()
    visitante = visitante_anonimo(request, identificador, dia)
    if tipo == "instalacao_confirmada":
        chave = f"{tipo}:{visitante}"  # 1 por aparelho, para sempre
    else:
        chave = f"{tipo}:{dia.isoformat()}:{visitante}"  # 1 por dia

    evento = EventoDownload(
        tipo=tipo,
        criado_em=_utc_naive(agora),
        dia_sp=dia,
        origem=classificar_origem(origem_link, site_anterior),
        plataforma=plataforma_do_navegador(ua),
        meio=meio if (tipo == "instalacao_confirmada" and meio in MEIOS_INSTALACAO) else None,
        visitante=visitante,
        chave_dedup=chave,
    )
    if db.query(EventoDownload.id).filter(EventoDownload.chave_dedup == chave).first():
        return False
    db.add(evento)
    try:
        db.commit()
    except IntegrityError:  # duas requisições ao mesmo tempo: a UNIQUE segura
        db.rollback()
        return False
    return True


def registrar_download_iniciado(request: Request) -> None:
    """Chamado por /apk/latest. Nunca pode atrapalhar a entrega do arquivo."""
    # Retomada de download (Range a partir de um byte > 0) é o mesmo download.
    faixa = (request.headers.get("range") or "").replace(" ", "").lower()
    if faixa and not faixa.startswith("bytes=0-"):
        return
    db = SessionLocal()
    try:
        q = request.query_params
        registrar_evento(
            db, request, "download_iniciado",
            identificador=q.get("v"), origem_link=q.get("o"), site_anterior=q.get("r"),
        )
    except Exception:
        logger.exception("estatisticas_download: falha ao registrar download (ignorada)")
        db.rollback()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Rota pública: a página /baixar e o app mandam os eventos do navegador
# ---------------------------------------------------------------------------
router_publico = APIRouter(prefix="/api/v1/estatisticas-download", tags=["Estatísticas de download"])


@router_publico.post("/evento", status_code=204)
async def receber_evento(request: Request, db: Session = Depends(get_db)):
    # sendBeacon manda text/plain; por isso o corpo é lido à mão.
    registrar_tentativa(f"estat_download:ip:{ip_do_cliente(request)}", 120, 10 * 60)
    try:
        corpo = json.loads((await request.body())[:2000] or b"{}")
    except ValueError:
        corpo = {}
    if not isinstance(corpo, dict) or corpo.get("tipo") not in TIPOS_DO_NAVEGADOR:
        raise HTTPException(status_code=400, detail="Evento inválido")
    try:
        registrar_evento(
            db, request, corpo["tipo"],
            identificador=str(corpo.get("visitante") or ""),
            origem_link=str(corpo.get("origem") or ""),
            site_anterior=str(corpo.get("referencia") or ""),
            meio=str(corpo.get("meio") or "") or None,
        )
    except Exception:
        logger.exception("estatisticas_download: falha ao registrar evento (ignorada)")
        db.rollback()
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Painel ADM (só admin)
# ---------------------------------------------------------------------------
router_admin = APIRouter(prefix="/admin/api/downloads", tags=["Admin"])

MAX_DIAS = 366


def _periodo(periodo: str, de: Optional[str], ate: Optional[str]) -> tuple:
    hoje = agora_sp().date()
    if periodo == "hoje":
        return hoje, hoje
    if periodo == "ontem":
        return hoje - timedelta(days=1), hoje - timedelta(days=1)
    if periodo == "7d":
        return hoje - timedelta(days=6), hoje
    if periodo == "30d":
        return hoje - timedelta(days=29), hoje
    if periodo == "personalizado":
        try:
            inicio, fim = date.fromisoformat(de or ""), date.fromisoformat(ate or "")
        except ValueError:
            raise HTTPException(status_code=400, detail="Informe as datas de início e fim (AAAA-MM-DD)")
        if fim < inicio:
            raise HTTPException(status_code=400, detail="A data final é anterior à inicial")
        if (fim - inicio).days >= MAX_DIAS:
            raise HTTPException(status_code=400, detail=f"Período máximo de {MAX_DIAS} dias")
        return inicio, fim
    raise HTTPException(status_code=400, detail="Período inválido")


def _vazio() -> dict:
    return {t: 0 for t in TIPOS}


def _contar(db: Session, inicio: Optional[date] = None, fim: Optional[date] = None) -> dict:
    q = db.query(EventoDownload.tipo, func.count(EventoDownload.id))
    if inicio is not None:
        q = q.filter(EventoDownload.dia_sp >= inicio, EventoDownload.dia_sp <= fim)
    total = _vazio()
    for tipo, n in q.group_by(EventoDownload.tipo).all():
        if tipo in total:
            total[tipo] = n
    return total


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


@router_admin.get("/resumo")
def resumo_downloads(
    periodo: str = "7d", de: Optional[str] = None, ate: Optional[str] = None,
    db: Session = Depends(get_db), admin=Depends(verificar_somente_admin),
):
    inicio, fim = _periodo(periodo, de, ate)
    hoje = agora_sp().date()
    ontem = hoje - timedelta(days=1)

    serie = {inicio + timedelta(days=i): _vazio() for i in range((fim - inicio).days + 1)}
    por_origem = {o: _vazio() for o in ORIGENS}
    por_plataforma = {p: _vazio() for p in PLATAFORMAS}
    instalacoes_por_meio = {m: 0 for m in MEIOS_INSTALACAO}
    linhas = (
        db.query(EventoDownload.dia_sp, EventoDownload.tipo, EventoDownload.origem,
                 EventoDownload.plataforma, EventoDownload.meio, func.count(EventoDownload.id))
        .filter(EventoDownload.dia_sp >= inicio, EventoDownload.dia_sp <= fim)
        .group_by(EventoDownload.dia_sp, EventoDownload.tipo, EventoDownload.origem,
                  EventoDownload.plataforma, EventoDownload.meio)
        .all()
    )
    for dia, tipo, origem, plataforma, meio, n in linhas:
        if tipo not in TIPOS:
            continue
        if dia in serie:
            serie[dia][tipo] += n
        por_origem.setdefault(origem, _vazio())[tipo] += n
        por_plataforma.setdefault(plataforma, _vazio())[tipo] += n
        if tipo == "instalacao_confirmada" and meio in instalacoes_por_meio:
            instalacoes_por_meio[meio] += n

    totais = _vazio()
    for valores in serie.values():
        for t in TIPOS:
            totais[t] += valores[t]

    primeiro = db.query(func.min(EventoDownload.criado_em)).scalar()
    return {
        "periodo": {"nome": periodo, "de": inicio.isoformat(), "ate": fim.isoformat()},
        "hoje_sp": hoje.isoformat(),
        "totais": totais,
        "totais_gerais": _contar(db),
        "hoje": _contar(db, hoje, hoje),
        "ontem": _contar(db, ontem, ontem),
        "serie": [{"dia": d.isoformat(), **v} for d, v in sorted(serie.items())],
        "por_origem": por_origem,
        "por_plataforma": por_plataforma,
        "instalacoes_por_meio": instalacoes_por_meio,
        # Antes desta data não existe registro: zero ali não quer dizer "ninguém baixou".
        "registro_desde": _iso_utc(primeiro),
    }


@router_admin.get("/eventos")
def listar_eventos_download(
    periodo: str = "7d", de: Optional[str] = None, ate: Optional[str] = None,
    tipo: Optional[str] = None, limite: int = 300,
    db: Session = Depends(get_db), admin=Depends(verificar_somente_admin),
):
    inicio, fim = _periodo(periodo, de, ate)
    q = db.query(EventoDownload).filter(EventoDownload.dia_sp >= inicio, EventoDownload.dia_sp <= fim)
    if tipo:
        if tipo not in TIPOS:
            raise HTTPException(status_code=400, detail="Tipo inválido")
        q = q.filter(EventoDownload.tipo == tipo)
    itens = q.order_by(EventoDownload.criado_em.desc(), EventoDownload.id.desc()).limit(max(1, min(limite, 1000))).all()
    return {
        "itens": [
            {
                "id": e.id, "tipo": e.tipo, "criado_em": _iso_utc(e.criado_em), "dia_sp": e.dia_sp.isoformat(),
                "origem": e.origem, "plataforma": e.plataforma, "meio": e.meio,
            }
            for e in itens
        ],
    }

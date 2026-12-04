"""
Central de Notificações do ADM: o ADM escreve título + mensagem e envia para TODOS os
freelancers, TODOS os proprietários ou TODOS os clientes ativos.

Reaproveita o que já existe, sem sistema paralelo:
1. Sino do app = tabela `notificacoes` (Notificacao tipo "aviso_adm", referencia_id = id do envio).
   Chega para todos, online ou offline: o app busca o sino a cada 20 s e ao abrir.
2. Tempo real = WebSocket /ws/notificacoes (realtime_manager), evento "aviso_adm": quem está com o
   app aberto/em segundo plano vê o aviso na hora (toast + notificação do Android).
3. Push com o app fechado = Firebase (firebase_config), só para quem tem device_token e com o
   Firebase ligado no servidor. Quem não tem entra em `sem_push`; nunca interrompe os demais.

Duplicidade: `chave` única por formulário (duplo clique/reenvio = o mesmo envio), a mesma mensagem
para o mesmo público é recusada por 10 min, e cada usuário recebe 1 Notificacao por envio.
"""

import logging
import re
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import firebase_config
from app.admin_routes import verificar_somente_admin
from app.database import SessionLocal, get_db
from app.models import EnvioNotificacaoAdm, Notificacao, Usuario
from app.realtime import realtime_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/api/central-notificacoes", tags=["Admin"])

TIPO_NOTIFICACAO = "aviso_adm"
# Público da tela → valor de usuarios.tipo no banco.
PUBLICOS = {
    "freelancers": ("barbeiro", "freelancers"),
    "proprietarios": ("barbearia", "proprietários"),
    "clientes": ("cliente", "clientes"),
}
JANELA_REPETICAO = timedelta(minutes=10)
_CHAVE_OK = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def _tipo_do_publico(publico: str) -> str:
    if publico not in PUBLICOS:
        raise HTTPException(status_code=400, detail="Público inválido")
    return PUBLICOS[publico][0]


def _consulta_destinatarios(db: Session, publico: str):
    """Usuários ativos do perfil: conta não excluída e não bloqueada pelo ADM."""
    return db.query(Usuario).filter(
        Usuario.tipo == _tipo_do_publico(publico),
        Usuario.excluido_em.is_(None),
        or_(Usuario.bloqueado_por_admin.is_(False), Usuario.bloqueado_por_admin.is_(None)),
    )


def _serializar(e: EnvioNotificacaoAdm) -> dict:
    return {
        "id": e.id, "publico": e.publico, "publico_nome": PUBLICOS.get(e.publico, ("", e.publico))[1],
        "titulo": e.titulo, "mensagem": e.mensagem, "admin_nome": e.admin_nome,
        "criado_em": e.criado_em.isoformat() if e.criado_em else None,
        "concluido_em": e.concluido_em.isoformat() if e.concluido_em else None,
        "status": e.status, "total_destinatarios": e.total_destinatarios, "tempo_real": e.tempo_real,
        "push_enviados": e.push_enviados, "push_falhas": e.push_falhas, "sem_push": e.sem_push,
        "push_situacao": e.push_situacao,
    }


@router.get("/destinatarios")
def contar_destinatarios(publico: str, db: Session = Depends(get_db), admin=Depends(verificar_somente_admin)):
    """Usado na confirmação: quantas pessoas vão receber."""
    q = _consulta_destinatarios(db, publico)
    total = q.count()
    com_aparelho = q.filter(Usuario.device_token.isnot(None), Usuario.device_token != "").count()
    return {
        "publico": publico, "publico_nome": PUBLICOS[publico][1], "total": total,
        "com_aparelho_push": com_aparelho if firebase_config.FIREBASE_DISPONIVEL else 0,
        "push_ativo_no_servidor": firebase_config.FIREBASE_DISPONIVEL,
    }


@router.get("/historico")
def historico_envios(publico: Optional[str] = None, limite: int = 100,
                     db: Session = Depends(get_db), admin=Depends(verificar_somente_admin)):
    q = db.query(EnvioNotificacaoAdm)
    if publico:
        _tipo_do_publico(publico)
        q = q.filter(EnvioNotificacaoAdm.publico == publico)
    itens = q.order_by(EnvioNotificacaoAdm.criado_em.desc(), EnvioNotificacaoAdm.id.desc()).limit(max(1, min(limite, 500))).all()
    return {"itens": [_serializar(e) for e in itens]}


class NovoEnvio(BaseModel):
    publico: str
    titulo: str
    mensagem: str
    chave: str  # gerada pela tela ao abrir o formulário


@router.post("/enviar")
def enviar_notificacao(
    dados: NovoEnvio, background_tasks: BackgroundTasks,
    db: Session = Depends(get_db), admin=Depends(verificar_somente_admin),
):
    _tipo_do_publico(dados.publico)
    titulo = " ".join((dados.titulo or "").split())
    mensagem = (dados.mensagem or "").strip()
    if not (3 <= len(titulo) <= 80):
        raise HTTPException(status_code=400, detail="O título precisa ter de 3 a 80 caracteres")
    if not (3 <= len(mensagem) <= 1000):
        raise HTTPException(status_code=400, detail="A mensagem precisa ter de 3 a 1000 caracteres")
    if not _CHAVE_OK.match(dados.chave or ""):
        raise HTTPException(status_code=400, detail="Chave de envio inválida")

    # Mesmo formulário de novo (duplo clique, rede caiu e a tela reenviou): devolve o envio que já existe.
    existente = db.query(EnvioNotificacaoAdm).filter(EnvioNotificacaoAdm.chave == dados.chave).first()
    if existente:
        return {"envio": _serializar(existente), "ja_enviado": True}

    repetido = (
        db.query(EnvioNotificacaoAdm)
        .filter(
            EnvioNotificacaoAdm.publico == dados.publico,
            EnvioNotificacaoAdm.titulo == titulo,
            EnvioNotificacaoAdm.mensagem == mensagem,
            EnvioNotificacaoAdm.criado_em >= datetime.utcnow() - JANELA_REPETICAO,
        )
        .first()
    )
    if repetido:
        raise HTTPException(
            status_code=409,
            detail="Esta mesma mensagem acabou de ser enviada para este público. Aguarde 10 minutos ou altere o texto.",
        )

    destinatarios = [u.id for u in _consulta_destinatarios(db, dados.publico).with_entities(Usuario.id).all()]
    envio = EnvioNotificacaoAdm(
        publico=dados.publico, titulo=titulo, mensagem=mensagem,
        admin_id=admin.id, admin_nome=admin.nome, chave=dados.chave,
        criado_em=datetime.utcnow(), status="ENVIANDO", total_destinatarios=len(destinatarios),
    )
    db.add(envio)
    try:
        db.flush()
        db.bulk_insert_mappings(Notificacao, [
            {"usuario_id": uid, "titulo": titulo, "mensagem": mensagem, "tipo": TIPO_NOTIFICACAO,
             "referencia_id": envio.id, "lido": False, "criado_em": envio.criado_em}
            for uid in destinatarios
        ])
        db.commit()
    except IntegrityError:  # o mesmo formulário chegou duas vezes ao mesmo tempo
        db.rollback()
        existente = db.query(EnvioNotificacaoAdm).filter(EnvioNotificacaoAdm.chave == dados.chave).first()
        if existente:
            return {"envio": _serializar(existente), "ja_enviado": True}
        raise
    db.refresh(envio)
    logger.info("Central de notificações: envio %s para %s (%s destinatários) por admin %s",
                envio.id, dados.publico, len(destinatarios), admin.id)

    background_tasks.add_task(_entregar_tempo_real_e_push, envio.id, set(destinatarios))
    return {"envio": _serializar(envio), "ja_enviado": False}


def _enviar_pushes(tokens: list, titulo: str, mensagem: str, envio_id: int) -> tuple:
    ok = falhas = 0
    for token in tokens:
        try:  # um aparelho com problema nunca interrompe os demais
            enviado = firebase_config.enviar_push_aviso(token, titulo, mensagem, {"tipo": TIPO_NOTIFICACAO, "envio_id": envio_id})
        except Exception:
            logger.warning("Central de notificações: push falhou para um aparelho do envio %s", envio_id)
            enviado = False
        if enviado:
            ok += 1
        else:
            falhas += 1
    return ok, falhas


async def _entregar_tempo_real_e_push(envio_id: int, destinatarios: set) -> None:
    """Depois que o sino já foi gravado. Qualquer falha aqui só fica registrada no histórico."""
    db = SessionLocal()
    try:
        envio = db.query(EnvioNotificacaoAdm).get(envio_id)
        if envio is None:
            return
        try:
            alcancados = await realtime_manager.enviar_para_usuarios(
                {"type": TIPO_NOTIFICACAO, "mensagem_id": envio.id, "titulo": envio.titulo, "mensagem": envio.mensagem},
                destinatarios,
            )
            envio.tempo_real = len(alcancados)
        except Exception:
            logger.exception("Central de notificações: falha no tempo real do envio %s", envio_id)

        tokens = []
        if destinatarios:
            tokens = [
                t for (t,) in db.query(Usuario.device_token)
                .filter(Usuario.id.in_(destinatarios), Usuario.device_token.isnot(None), Usuario.device_token != "")
                .all()
            ]
        if not firebase_config.FIREBASE_DISPONIVEL:
            envio.sem_push = len(destinatarios)
            envio.push_situacao = ("Push (Firebase) desligado no servidor: o aviso ficou no sino de todos e "
                                   "apareceu na hora para quem estava com o app conectado.")
        else:
            ok, falhas = await run_in_threadpool(_enviar_pushes, tokens, envio.titulo, envio.mensagem, envio.id)
            envio.push_enviados, envio.push_falhas = ok, falhas
            envio.sem_push = len(destinatarios) - len(tokens)
            envio.push_situacao = (f"{envio.sem_push} sem aparelho habilitado para push; {falhas} falha(s) no push. "
                                   "Todos receberam no sino.")
        envio.status = "CONCLUIDO"
        envio.concluido_em = datetime.utcnow()
        db.commit()
    except Exception:
        logger.exception("Central de notificações: falha ao concluir o envio %s", envio_id)
        db.rollback()
    finally:
        db.close()

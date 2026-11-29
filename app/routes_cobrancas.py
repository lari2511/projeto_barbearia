"""
Cobranças via Pix (Mercado Pago).

Fluxo: app pede a cobrança -> backend cria o Pix no Mercado Pago -> app mostra o
Pix Copia e Cola e acompanha o status -> Mercado Pago notifica o webhook ->
backend consulta o pagamento na API e, se aprovado, libera (uma única vez).

Copiar o Pix ou abrir a tela NÃO muda nada: só a aprovação consultada no provedor.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import models
from app.cobrancas import servico
from app.cobrancas.constantes import Finalidade, METODOS_HABILITADOS
from app.cobrancas.provedores import (
    ErroProvedor,
    ProvedorNaoConfigurado,
    pix_disponivel,
    validar_assinatura_webhook,
)
from app.database import get_db
from app.routes import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/cobrancas", tags=["Cobranças Pix"])


class CobrancaCadeirasRequest(BaseModel):
    cadeiras_ativas: int


class CobrancaCandidaturaVagaRequest(BaseModel):
    vaga_id: int
    confirmacao: bool = False  # Pix para CONFIRMAR a diária (crédito já usado em outra confirmação)


def _criar(db: Session, usuario, finalidade: Finalidade, dados: Optional[dict] = None) -> dict:
    try:
        c = servico.criar_cobranca_pix(db, usuario, finalidade.value, dados)
    except ProvedorNaoConfigurado:
        raise HTTPException(status_code=503, detail="Pagamento via Pix ainda não está disponível.")
    except ErroProvedor as exc:
        logger.error("[cobrancas] falha ao criar Pix (%s) usuario=%s: %s", finalidade.value, usuario.id, exc)
        raise HTTPException(status_code=502, detail="Não foi possível gerar o Pix agora. Tente novamente.")
    return servico.serializar(c)


@router.get("/config")
def configuracao_pagamentos():
    """O app usa para saber se o Pix já está ativo (credenciais configuradas no backend)."""
    from app.cobrancas import candidatura_vaga

    return {
        "pix_disponivel": pix_disponivel(),
        "metodos": sorted(m.value for m in METODOS_HABILITADOS),
        "taxa_candidatura_vaga": {
            "ativa": candidatura_vaga.taxa_ativa(),
            "valor": candidatura_vaga.VALOR_CANDIDATURA,
        },
    }


@router.get("/cadeiras/orcamento")
def orcamento_cadeiras(
    cadeiras_ativas: int,
    db: Session = Depends(get_db),
    usuario_atual=Depends(get_current_user),
):
    """Proprietário: quanto custam as cadeiras novas. É o mesmo cálculo que gera o Pix."""
    from app.cobrancas.efeitos import orcar_cadeiras

    orc = orcar_cadeiras(db, usuario_atual, cadeiras_ativas)
    orc.pop("barbearia")
    return orc


@router.post("/pix/assinatura-cadeiras")
def criar_pix_assinatura_cadeiras(
    dados: CobrancaCadeirasRequest,
    db: Session = Depends(get_db),
    usuario_atual=Depends(get_current_user),
):
    """Proprietário: cobrança das cadeiras novas. As cadeiras só são liberadas após o pagamento aprovado."""
    return _criar(db, usuario_atual, Finalidade.ASSINATURA_CADEIRAS, {"cadeiras_ativas": dados.cadeiras_ativas})


@router.post("/pix/mensalidade")
def criar_pix_mensalidade(
    db: Session = Depends(get_db),
    usuario_atual=Depends(get_current_user),
):
    """Proprietário: cobrança da mensalidade. Renova/desbloqueia só após o pagamento aprovado."""
    return _criar(db, usuario_atual, Finalidade.MENSALIDADE_BARBEARIA)


@router.post("/pix/taxa-freelancer")
def criar_pix_taxa_freelancer(
    db: Session = Depends(get_db),
    usuario_atual=Depends(get_current_user),
):
    """Freelancer: cobrança da taxa BarberMove em aberto. Fica PAGA só após o pagamento aprovado."""
    return _criar(db, usuario_atual, Finalidade.TAXA_FREELANCER)


@router.post("/pix/candidatura-vaga")
def criar_pix_candidatura_vaga(
    dados: CobrancaCandidaturaVagaRequest,
    db: Session = Depends(get_db),
    usuario_atual=Depends(get_current_user),
):
    """
    Freelancer: Pix da taxa de candidatura (R$ 3,00) de uma vaga de diária. A candidatura só é
    registrada (e só aparece para o dono) quando o Mercado Pago confirma o pagamento.
    Repetir o pedido para a mesma vaga devolve o mesmo Pix em aberto.
    """
    from app.routes_on_demand import _expirar_vagas_vencidas

    _expirar_vagas_vencidas(db)  # fora da trava da criação (faz commit)
    referencia = {"vaga_id": dados.vaga_id}
    if dados.confirmacao:
        referencia["confirmacao"] = True
    return _criar(db, usuario_atual, Finalidade.CANDIDATURA_VAGA, referencia)


@router.get("/creditos-candidatura")
def creditos_candidatura(
    db: Session = Depends(get_db),
    usuario_atual=Depends(get_current_user),
):
    """
    Freelancer: saldo de créditos de candidatura (R$ 3,00 cada) e histórico de movimentações.
    Só leitura: o saldo muda apenas no backend (Pix confirmado, escolha e cancelamento do dono).
    """
    if usuario_atual.tipo != "barbeiro":
        raise HTTPException(status_code=403, detail="Apenas freelancers têm créditos de candidatura")
    from app.cobrancas import candidatura_vaga
    from app.routes_on_demand import _expirar_vagas_vencidas

    _expirar_vagas_vencidas(db)
    return candidatura_vaga.extrato(db, usuario_atual.id)


@router.get("/gratuidade-candidatura")
def gratuidade_candidatura(usuario_atual=Depends(get_current_user)):
    """
    Freelancer: situação dos 30 dias grátis de candidatura, para o aviso do Home. Só leitura e
    sempre pelo cálculo oficial (candidatura_vaga.fim_gratuidade/em_gratuidade, horário de SP,
    contado do cadastro). O app não faz conta de data: só exibe o que vem daqui.
    """
    if usuario_atual.tipo != "barbeiro":
        raise HTTPException(status_code=403, detail="Apenas freelancers têm período gratuito de candidatura")
    import math

    from app.cobrancas import candidatura_vaga
    from app.vencimento_cadeiras import agora_utc, para_sp

    agora = agora_utc()
    fim = candidatura_vaga.fim_gratuidade(usuario_atual)
    ativa = candidatura_vaga.em_gratuidade(usuario_atual, agora)
    dias_restantes = None
    if fim is not None:
        dias_restantes = max(0, math.ceil((fim - agora).total_seconds() / 86400)) if ativa else 0
    return {
        "em_gratuidade": ativa,
        "dias_gratuitos": candidatura_vaga.DIAS_GRATUITOS,
        "fim_gratuidade": fim.isoformat() + "Z" if fim else None,
        # Já formatado no horário de São Paulo (o celular pode estar em outro fuso).
        "fim_gratuidade_texto": para_sp(fim).strftime("%d/%m/%Y às %H:%M") if fim else None,
        "dias_restantes": dias_restantes,
        "ultimos_dias": bool(ativa and dias_restantes is not None and dias_restantes <= 3),
        "valor_taxa": candidatura_vaga.VALOR_CANDIDATURA,
    }


@router.get("/gratuidade-cadeira")
def gratuidade_cadeira_dono(db: Session = Depends(get_db), usuario_atual=Depends(get_current_user)):
    """
    Proprietário: situação dos 30 dias grátis da 1ª cadeira, para o aviso do Home. Só leitura
    (além de gravar a mudança de status). Cálculo oficial em app/gratuidade_cadeira.py.
    """
    if usuario_atual.tipo != "barbearia":
        raise HTTPException(status_code=403, detail="Apenas proprietários têm a cadeira grátis de lançamento")
    from app import gratuidade_cadeira

    dados = gratuidade_cadeira.situacao(db, usuario_atual)
    db.commit()
    return dados


@router.get("/{identificador}")
def consultar_cobranca(
    identificador: str,
    db: Session = Depends(get_db),
    usuario_atual=Depends(get_current_user),
):
    """Status da cobrança. Enquanto aguarda, consulta o provedor (caso a notificação atrase)."""
    c = db.query(models.Cobranca).filter(models.Cobranca.identificador == identificador).first()
    if not c or c.usuario_id != usuario_atual.id:
        raise HTTPException(status_code=404, detail="Cobrança não encontrada")
    try:
        c = servico.sincronizar(db, c)
    except (ProvedorNaoConfigurado, ErroProvedor) as exc:
        logger.warning("[cobrancas] consulta %s falhou: %s", identificador, exc)
    from app.cobrancas import candidatura_vaga
    candidatura_vaga.emitir_avisos_em_thread(db)  # candidatura liberada nesta consulta: avisa o dono
    return servico.serializar(c)


@router.post("/webhook/mercadopago")
async def webhook_mercadopago(request: Request, db: Session = Depends(get_db)):
    """
    Notificação do Mercado Pago. Aceita o formato Webhooks (?data.id=..&type=payment)
    e o legado IPN (?topic=payment&id=..). O status nunca é lido do corpo: o pagamento
    é sempre consultado na API do Mercado Pago.
    """
    params = request.query_params
    try:
        corpo = await request.json()
    except Exception:
        corpo = {}
    if not isinstance(corpo, dict):
        corpo = {}

    tipo = params.get("type") or params.get("topic") or corpo.get("type") or corpo.get("topic")
    data_id = params.get("data.id") or (corpo.get("data") or {}).get("id") or params.get("id")

    assinada = validar_assinatura_webhook(
        x_signature=request.headers.get("x-signature"),
        x_request_id=request.headers.get("x-request-id"),
        data_id=params.get("data.id") or data_id,
    )
    if not assinada:
        # Em produção o MP entrega para a notification_url do Pix só o IPN (?topic=payment&id=..),
        # com x-signature que não confere com esse formato. Antes isso dava 401 e o pagamento só
        # era conciliado se o app estivesse com a tela aberta. Agora a notificação não assinada
        # ainda dispara a consulta ao MP, mas só para um pagamento que já é de uma cobrança nossa.
        logger.warning("[cobrancas] webhook sem assinatura válida: type=%s id=%s (segue só para cobrança conhecida)",
                       tipo, data_id)
    else:
        logger.info("[cobrancas] webhook recebido e validado: type=%s data.id=%s", tipo, data_id)
    if tipo != "payment" or not data_id:
        return {"ok": True, "ignorado": True}

    try:
        c = servico.processar_notificacao(db, str(data_id), assinada=assinada)
    except ProvedorNaoConfigurado:
        logger.error("[cobrancas] webhook recebido sem MERCADOPAGO_ACCESS_TOKEN configurado")
        raise HTTPException(status_code=503, detail="Provedor não configurado")
    except ErroProvedor as exc:
        # 5xx faz o Mercado Pago reenviar a notificação depois.
        logger.error("[cobrancas] webhook: falha ao consultar pagamento %s: %s", data_id, exc)
        raise HTTPException(status_code=502, detail="Falha ao consultar o pagamento")

    from app.cobrancas import candidatura_vaga
    await candidatura_vaga.emitir_avisos(db)  # candidatura liberada por este webhook: avisa o dono

    return {"ok": True, "cobranca": c.identificador if c else None, "status": c.status if c else None}

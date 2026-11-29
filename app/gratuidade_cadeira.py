"""
30 dias grátis na 1ª cadeira de todo proprietário novo (regras de lançamento, 2026-11-29).

Regras (fonte única; o app só exibe o que vem de situacao()):
- Concedida UMA vez por proprietário, no momento em que o cadastro é concluído. A linha em
  `gratuidades_cadeira` é única por dono e por barbearia: sair/entrar, editar o perfil ou
  reinstalar o app nunca concede de novo nem reinicia a contagem.
- O benefício é uma cadeira contratada de verdade (origem "gratuidade_lancamento") com valor
  de R$ 47,90 e vencimento em conclusão do cadastro + 30 dias. Assim ela conta como cadeira
  paga em todas as regras que já existem (limite de anúncio, seleção, diárias), sem nenhuma
  exceção espalhada pelo código, e expira sozinha pelo mesmo critério das outras cadeiras.
- Depois dos 30 dias ela fica vencida: não anuncia vaga nova (vagas.cadeiras_pagas), mas nada
  é apagado. Para continuar, o dono gera e paga o Pix da mensalidade (R$ 47,90 da 1ª cadeira).
  Não existe cobrança automática: só o Pix que o próprio dono gera e paga renova a cadeira.
- Status: GRATUITO (antes do fim), EXPIRADO (passou do fim sem pagamento) e CONVERTIDO (a
  cadeira foi paga e vale além do fim da gratuidade).
- Só ganha quem nunca teve cadeira contratada: dono que já assinava não recebe o benefício.

Datas em UTC sem fuso (padrão do banco). O texto para a tela sai no horário de São Paulo.
"""

import logging
import math
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app import vencimento_cadeiras as venc

logger = logging.getLogger(__name__)

DIAS_GRATUITOS = 30

STATUS_GRATUITO = "GRATUITO"
STATUS_EXPIRADO = "EXPIRADO"
STATUS_CONVERTIDO = "CONVERTIDO"

DETALHE_HISTORICO = f"{DIAS_GRATUITOS} dias grátis de lançamento (1ª cadeira)"


def _valor_primeira_cadeira() -> float:
    from app.routes_assinaturas import PRECO_CADEIRA_CHEIO

    return PRECO_CADEIRA_CHEIO


def _barbearia_do_dono(db: Session, usuario: models.Usuario) -> Optional[models.Barbearia]:
    return (
        db.query(models.Barbearia)
        .filter(models.Barbearia.usuario_id == usuario.id)
        .order_by(models.Barbearia.id.asc())
        .first()
    )


def gratuidade_do_dono(db: Session, usuario_id: int) -> Optional[models.GratuidadeCadeira]:
    return db.query(models.GratuidadeCadeira).filter(models.GratuidadeCadeira.usuario_id == usuario_id).first()


def conceder(
    db: Session,
    usuario: models.Usuario,
    barbearia: Optional[models.Barbearia] = None,
    agora: Optional[datetime] = None,
) -> Optional[models.GratuidadeCadeira]:
    """
    Concede os 30 dias grátis na 1ª cadeira ao concluir o cadastro do proprietário. Idempotente:
    quem já recebeu (ou já teve cadeira contratada) não recebe de novo. Não faz commit.
    """
    if usuario.tipo != "barbearia":
        return None
    existente = gratuidade_do_dono(db, usuario.id)
    if existente:
        return existente

    barbearia = barbearia or _barbearia_do_dono(db, usuario)
    if barbearia is None:
        return None
    if barbearia.id is None:
        db.flush()
    if db.query(models.GratuidadeCadeira.id).filter(models.GratuidadeCadeira.barbearia_id == barbearia.id).first():
        return None
    # Benefício de lançamento é para quem chega agora: dono que já contratou cadeira não ganha.
    if db.query(models.CadeiraContratada.id).filter(models.CadeiraContratada.barbearia_id == barbearia.id).first():
        return None
    assinatura = db.query(models.AssinaturaBarbearia).filter(
        models.AssinaturaBarbearia.barbearia_id == barbearia.id
    ).first()
    if assinatura and (assinatura.quantidade_cadeiras or 0) > 0:
        return None

    from app.routes_assinaturas import (
        _garantir_linhas_cadeiras,
        _registrar_cadeiras,
        _resumo_ativo_cadeiras,
        _sincronizar_totais_assinatura,
    )

    agora = agora or venc.agora_utc()
    fim = agora + timedelta(days=DIAS_GRATUITOS)
    try:
        # Savepoint: clique duplo / duas requisições ao mesmo tempo esbarram na linha única e
        # não levam junto o resto da transação de quem chamou (o cadastro).
        with db.begin_nested():
            if assinatura is None:
                assinatura = models.AssinaturaBarbearia(
                    barbearia_id=barbearia.id,
                    quantidade_cadeiras=0,
                    valor_mensalidade=0,
                    valor_por_cadeira="[]",
                    economia_mensal=0,
                    # Nada foi pago: o histórico da cadeira grátis não registra forma de pagamento.
                    metodo_pagamento_preferido=None,
                    dia_vencimento=venc.para_sp(fim).day,
                    proximo_vencimento=fim,
                    status="ativa",
                )
                db.add(assinatura)
                db.flush()
            elif str(assinatura.status).lower() != "ativa":
                assinatura.status = "ativa"
                assinatura.motivo_suspensao = None

            _registrar_cadeiras(
                db=db,
                assinatura=assinatura,
                quantidade=1,
                origem=models.OrigemContratacaoCadeira.GRATUIDADE_LANCAMENTO.value,
                precos=[_valor_primeira_cadeira()],
                data_contratacao=agora,
                data_proxima=fim,
                detalhe=DETALHE_HISTORICO,
            )
            ativas = _resumo_ativo_cadeiras(db, assinatura.id)
            _sincronizar_totais_assinatura(assinatura, ativas, agora)
            _garantir_linhas_cadeiras(db, barbearia.id, assinatura.quantidade_cadeiras)

            cadeira = next(
                (c for c in ativas if c.origem_contratacao == models.OrigemContratacaoCadeira.GRATUIDADE_LANCAMENTO.value),
                None,
            )
            gratuidade = models.GratuidadeCadeira(
                usuario_id=usuario.id,
                barbearia_id=barbearia.id,
                cadeira_contratada_id=cadeira.id if cadeira else None,
                cadastro_concluido_em=agora,
                inicio_em=agora,
                fim_em=fim,
                status=STATUS_GRATUITO,
            )
            db.add(gratuidade)
            db.flush()
    except IntegrityError:
        logger.info("[gratuidade] dono %s já tinha a gratuidade (requisição simultânea)", usuario.id)
        return gratuidade_do_dono(db, usuario.id)

    logger.info("[gratuidade] dono %s / barbearia %s: 1ª cadeira grátis até %s UTC", usuario.id, barbearia.id, fim)
    return gratuidade


def _cadeira(db: Session, gratuidade: models.GratuidadeCadeira) -> Optional[models.CadeiraContratada]:
    if not gratuidade.cadeira_contratada_id:
        return None
    return db.query(models.CadeiraContratada).filter(
        models.CadeiraContratada.id == gratuidade.cadeira_contratada_id
    ).first()


def status_atual(db: Session, gratuidade: models.GratuidadeCadeira, agora: Optional[datetime] = None) -> str:
    """CONVERTIDO se a cadeira foi paga além do fim da gratuidade; senão GRATUITO/EXPIRADO pelo relógio."""
    agora = agora or venc.agora_utc()
    cadeira = _cadeira(db, gratuidade)
    if cadeira is not None and cadeira.data_proxima_cobranca and cadeira.data_proxima_cobranca > gratuidade.fim_em:
        return STATUS_CONVERTIDO
    if gratuidade.status == STATUS_CONVERTIDO:
        return STATUS_CONVERTIDO  # já foi paga um dia: não volta a "expirado" no histórico
    return STATUS_GRATUITO if agora <= gratuidade.fim_em else STATUS_EXPIRADO


def sincronizar(db: Session, gratuidade: models.GratuidadeCadeira, agora: Optional[datetime] = None) -> str:
    """Grava o status calculado (e quando mudou). Não faz commit."""
    agora = agora or venc.agora_utc()
    novo = status_atual(db, gratuidade, agora)
    if novo != gratuidade.status:
        if novo == STATUS_EXPIRADO and gratuidade.expirado_em is None:
            gratuidade.expirado_em = gratuidade.fim_em
        if novo == STATUS_CONVERTIDO and gratuidade.convertido_em is None:
            gratuidade.convertido_em = agora
        gratuidade.status = novo
    return novo


def sincronizar_da_barbearia(db: Session, barbearia_id: int, agora: Optional[datetime] = None) -> None:
    """Chamado depois de um pagamento de mensalidade: marca CONVERTIDO na hora. Não faz commit."""
    gratuidade = db.query(models.GratuidadeCadeira).filter(models.GratuidadeCadeira.barbearia_id == barbearia_id).first()
    if gratuidade:
        sincronizar(db, gratuidade, agora)


def situacao(db: Session, usuario: models.Usuario, agora: Optional[datetime] = None) -> dict:
    """O que o aviso do Home do proprietário mostra. Só o backend faz conta de data."""
    agora = agora or venc.agora_utc()
    gratuidade = gratuidade_do_dono(db, usuario.id)
    base = {
        "tem_gratuidade": gratuidade is not None,
        "dias_gratuitos": DIAS_GRATUITOS,
        "valor_primeira_cadeira": _valor_primeira_cadeira(),
    }
    if gratuidade is None:
        return base

    status = sincronizar(db, gratuidade, agora)
    cadeira = _cadeira(db, gratuidade)
    restante = (gratuidade.fim_em - agora).total_seconds()
    dias_restantes = max(0, math.ceil(restante / 86400)) if status == STATUS_GRATUITO else 0

    valor_devido = None
    if status == STATUS_EXPIRADO:
        from app.routes_assinaturas import mensalidade_devida

        assinatura = db.query(models.AssinaturaBarbearia).filter(
            models.AssinaturaBarbearia.barbearia_id == gratuidade.barbearia_id
        ).first()
        if assinatura:
            valor_devido = mensalidade_devida(db, assinatura, agora)[0]

    return {
        **base,
        "status": status,
        "inicio": gratuidade.inicio_em.isoformat() + "Z",
        "fim": gratuidade.fim_em.isoformat() + "Z",
        # Já no horário de São Paulo (o celular pode estar em outro fuso).
        "fim_texto": venc.para_sp(gratuidade.fim_em).strftime("%d/%m/%Y às %H:%M"),
        "dias_restantes": dias_restantes,
        "ultimo_dia": status == STATUS_GRATUITO and dias_restantes <= 1,
        "cadeira_contratada_id": gratuidade.cadeira_contratada_id,
        # Pagamento da assinatura da cadeira beneficiada: em dia (grátis ou paga) ou vencida.
        "pagamento_em_dia": bool(cadeira and cadeira.ativa and venc.esta_em_dia(cadeira, agora)),
        "valor_mensalidade_devida": valor_devido,
    }

"""
Taxa de candidatura a vaga de diária (finalidade CANDIDATURA_VAGA): R$ 3,00 por candidatura.

Fluxo:
1. Freelancer toca em "Candidatar-se" -> POST /on-demand/cadeiras-acionadas/{id}/candidatar-se.
   Com a taxa ativa e sem crédito, a API responde 402 e NADA é registrado.
2. O app gera o Pix em POST /api/v1/cobrancas/pix/candidatura-vaga (mesmo módulo de cobranças
   dos outros pagamentos). Antes de cobrar, todas as regras da candidatura são validadas.
3. O Mercado Pago confirma (webhook / consulta / conciliação) -> `aplicar` cria a candidatura,
   uma única vez, e o dono é avisado. Antes disso o dono não vê candidatura nenhuma.
4. Pago, mas a candidatura não pôde ser concluída (vaga fechou, falha ao gravar): o valor vira
   CRÉDITO (CandidaturaPaga.status=CREDITO) e a próxima candidatura usa o crédito sem novo Pix.

Créditos (2026-11-17): o Pix confirmado gera um crédito de R$ 3,00 que fica VINCULADO à
candidatura e continua no saldo. Só é CONSUMIDO quando o dono escolhe o freelancer
(consumir_na_escolha). Dono escolheu outro / vaga encerrou: volta a ficar livre (CREDITO).
Dono cancelou depois de escolher: devolvido ao saldo (devolver_no_cancelamento). Tudo fica no
histórico MovimentacaoCreditoCandidatura, com chave única por evento (idempotência).

Um pagamento, várias candidaturas (2026-11-25): com crédito no saldo (livre ou preso a outra
candidatura) o freelancer se candidata a quantas vagas quiser sem novo Pix. O crédito só é
consumido ao CONFIRMAR uma diária (consumir_na_confirmacao); se ele já foi usado em outra
confirmação, a nova confirmação pede outro Pix de R$ 3,00 (mesma finalidade, referência
"confirmacao"). Dono cancelou depois da confirmação: devolvido uma vez. Desistência: não volta.

Liga/desliga: TAXA_CANDIDATURA_VAGA_ATIVA=1 no ambiente (e o Pix do Mercado Pago configurado).
Desligada, a candidatura funciona exatamente como antes.

Gratuidade: cada freelancer tem 30 dias grátis contados do próprio cadastro (Usuario.criado_em);
nesse período candidata-se sem taxa. Taxa já paga numa vaga nunca é cobrada de novo nela.
"""

import logging
import os
from datetime import datetime, timedelta
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app import models

logger = logging.getLogger(__name__)

VALOR_CANDIDATURA = 3.00
DIAS_GRATUITOS = 30  # gratuidade individual, contada de Usuario.criado_em

CREDITO = "CREDITO"        # livre: usado na próxima candidatura sem novo Pix
VINCULADO = "VINCULADO"    # preso à candidatura em andamento; ainda no saldo
CONSUMIDO = "CONSUMIDO"    # dono escolheu o freelancer; saiu do saldo
CONCLUIDA = "CONCLUIDA"    # legado (consumia na candidatura): tratado como VINCULADO
STATUS_NO_SALDO = (CREDITO, VINCULADO, CONCLUIDA)
STATUS_NA_VAGA = (VINCULADO, CONCLUIDA, CONSUMIDO)

# Tipos de movimentação (MovimentacaoCreditoCandidatura.tipo)
MOV_PIX_CONFIRMADO = "PIX_CONFIRMADO"
MOV_GERADO = "CREDITO_GERADO"
MOV_VINCULADO = "CREDITO_VINCULADO"
MOV_LIBERADO = "CREDITO_LIBERADO"
MOV_CONSUMIDO = "CREDITO_CONSUMIDO"
MOV_DEVOLVIDO = "CREDITO_DEVOLVIDO"

MENSAGEM_PAGAMENTO_CONFIRMACAO = (
    "Seu crédito de R$ 3,00 já foi usado em outra diária confirmada. Para confirmar esta diária, "
    "pague a taxa de R$ 3,00 via Pix."
)

MENSAGEM_PAGAMENTO_NECESSARIO = (
    "Para se candidatar a esta vaga de diária, pague a taxa de candidatura de R$ 3,00 via Pix. "
    "A candidatura é enviada assim que o pagamento for confirmado."
)

# Avisos (push + websocket) gerados dentro da transação; a rota emite depois do commit.
_CHAVE_AVISOS = "avisos_candidatura_paga"


def taxa_ativa() -> bool:
    from app.cobrancas.provedores import pix_disponivel

    ligada = (os.getenv("TAXA_CANDIDATURA_VAGA_ATIVA") or "").strip().lower() in ("1", "true", "sim", "on")
    return ligada and pix_disponivel()


def fim_gratuidade(usuario: models.Usuario) -> Optional[datetime]:
    """
    Fim dos 30 dias grátis do freelancer, contados da data e hora do próprio cadastro.
    Calculado no horário oficial de São Paulo (30 dias corridos, mesmo horário do relógio de SP)
    e devolvido em UTC sem fuso, o formato do banco. Ex.: cadastro 17/11 10:00 (SP) -> grátis
    até 17/12 10:00 (SP), exclusive.
    """
    from app.vencimento_cadeiras import para_sp, para_utc_naive

    if not usuario or usuario.criado_em is None:
        return None
    cadastro_sp = para_sp(usuario.criado_em)
    return para_utc_naive(cadastro_sp + timedelta(days=DIAS_GRATUITOS))


def em_gratuidade(usuario: models.Usuario, agora: Optional[datetime] = None) -> bool:
    """
    Dentro dos 30 dias grátis do cadastro? Individual, por freelancer.
    Sem data de cadastro (não deveria acontecer: a coluna tem default) não cobra:
    melhor deixar passar do que cobrar quem talvez tenha direito à gratuidade.
    """
    fim = fim_gratuidade(usuario)
    if fim is None:
        logger.warning("[candidatura_vaga] usuário %s sem criado_em; tratado como em gratuidade",
                       getattr(usuario, "id", None))
        return True
    if agora is None:
        from app.vencimento_cadeiras import agora_utc

        agora = agora_utc()  # relógio do servidor, nunca o do celular
    return agora < fim


def credito_da_vaga(db: Session, freelancer_id: int, vaga_id: int, travar: bool = False) -> Optional[models.CandidaturaPaga]:
    """Crédito já preso (ou consumido) nesta vaga: a taxa desta vaga já foi paga."""
    q = db.query(models.CandidaturaPaga).filter(
        models.CandidaturaPaga.freelancer_id == freelancer_id,
        models.CandidaturaPaga.vaga_utilizada_id == vaga_id,
        models.CandidaturaPaga.status.in_(STATUS_NA_VAGA),
    ).order_by(models.CandidaturaPaga.id)
    if travar:
        q = q.with_for_update()
    return q.first()


def ja_pagou_vaga(db: Session, freelancer_id: int, vaga_id: int) -> bool:
    """Já há crédito desta vaga? Então não cobra de novo (mesma vaga, mesmo freelancer)."""
    return credito_da_vaga(db, freelancer_id, vaga_id) is not None


def exige_pagamento(db: Session, usuario: models.Usuario, vaga: models.CadeiraAcionada) -> bool:
    """
    Esta candidatura precisa da taxa? Só vaga de diária (anúncio ou enviada direto: "Aceitar"
    é candidatura), com a cobrança ligada, fora dos 30 dias grátis do freelancer e sem taxa
    já paga nesta mesma vaga.
    """
    from app.vagas import TIPO_VAGA_DIARIA

    if not taxa_ativa() or vaga.tipo_servico != TIPO_VAGA_DIARIA:
        return False
    if em_gratuidade(usuario):
        return False
    return not ja_pagou_vaga(db, usuario.id, vaga.id)


def credito_disponivel(db: Session, freelancer_id: int, travar: bool = False) -> Optional[models.CandidaturaPaga]:
    """Crédito livre (não preso a candidatura) para usar numa nova candidatura."""
    q = db.query(models.CandidaturaPaga).filter(
        models.CandidaturaPaga.freelancer_id == freelancer_id,
        models.CandidaturaPaga.status == CREDITO,
    ).order_by(models.CandidaturaPaga.id)
    if travar:
        q = q.with_for_update()
    return q.first()


def tem_credito_no_saldo(db: Session, freelancer_id: int) -> bool:
    """Algum crédito ainda não consumido (livre ou preso a candidatura): candidata-se sem novo Pix."""
    return db.query(models.CandidaturaPaga.id).filter(
        models.CandidaturaPaga.freelancer_id == freelancer_id,
        models.CandidaturaPaga.status.in_(STATUS_NO_SALDO),
    ).first() is not None


def confirmacao_exige_credito(db: Session, usuario: models.Usuario, vaga: models.CadeiraAcionada) -> bool:
    """
    Confirmar esta diária consome um crédito? Só com a taxa ligada, em vaga de diária, e quando a
    candidatura foi feita fora dos 30 dias grátis (quem se candidatou no período grátis confirma
    sem pagar, como sempre foi).
    """
    from app.vagas import TIPO_VAGA_DIARIA
    from app.vagas_selecao import candidatura_de

    if not taxa_ativa() or vaga.tipo_servico != TIPO_VAGA_DIARIA:
        return False
    fim = fim_gratuidade(usuario)
    if fim is None:
        return False
    candidatura = candidatura_de(db, vaga.id, usuario.id)
    if candidatura is not None and candidatura.criado_em is not None:
        return candidatura.criado_em >= fim
    return not em_gratuidade(usuario)


# ============================================================
# SALDO E MOVIMENTAÇÕES (backend é a única fonte do saldo)
# ============================================================

def _moeda(valor: float) -> str:
    return f"R$ {valor:.2f}".replace(".", ",")


def saldo(db: Session, freelancer_id: int) -> float:
    """Créditos do freelancer ainda não consumidos (livres + presos a candidaturas em andamento)."""
    total = sum(
        float(v or 0.0)
        for (v,) in db.query(models.CandidaturaPaga.valor).filter(
            models.CandidaturaPaga.freelancer_id == freelancer_id,
            models.CandidaturaPaga.status.in_(STATUS_NO_SALDO),
        ).all()
    )
    return round(total, 2)


def _movimentar(
    db: Session,
    credito: models.CandidaturaPaga,
    tipo: str,
    chave: str,
    descricao: str,
    valor: float = 0.0,
    vaga_id: Optional[int] = None,
    candidatura_id: Optional[int] = None,
) -> Optional[models.MovimentacaoCreditoCandidatura]:
    """
    Grava a movimentação uma única vez por `chave` (idempotência; a coluna também é única).
    saldo_depois = saldo da movimentação anterior do freelancer + valor (extrato encadeado);
    os testes conferem que o fim da cadeia é igual a saldo(), calculado dos créditos. Não faz commit.
    """
    db.flush()
    if db.query(models.MovimentacaoCreditoCandidatura.id).filter(
        models.MovimentacaoCreditoCandidatura.chave == chave
    ).first():
        return None
    anterior = db.query(models.MovimentacaoCreditoCandidatura.saldo_depois).filter(
        models.MovimentacaoCreditoCandidatura.freelancer_id == credito.freelancer_id,
    ).order_by(models.MovimentacaoCreditoCandidatura.id.desc()).first()
    mov = models.MovimentacaoCreditoCandidatura(
        freelancer_id=credito.freelancer_id,
        credito_id=credito.id,
        cobranca_id=credito.cobranca_id,
        vaga_id=vaga_id,
        candidatura_id=candidatura_id,
        tipo=tipo,
        valor=round(valor, 2),
        saldo_depois=round(float(anterior[0] if anterior else 0.0) + valor, 2),
        descricao=descricao,
        chave=chave,
        criado_em=datetime.utcnow(),
    )
    db.add(mov)
    db.flush()
    return mov


def _seq(db: Session, credito: models.CandidaturaPaga, tipo: str) -> int:
    """Ordem do evento informativo no crédito (o mesmo crédito pode ser vinculado mais de uma vez)."""
    return db.query(models.MovimentacaoCreditoCandidatura.id).filter(
        models.MovimentacaoCreditoCandidatura.credito_id == credito.id,
        models.MovimentacaoCreditoCandidatura.tipo == tipo,
    ).count() + 1


def _registrar_geracao(db: Session, credito: models.CandidaturaPaga, cobranca: Optional[models.Cobranca] = None) -> None:
    """Pix confirmado + crédito gerado (+R$ 3,00). Idempotente pela cobrança."""
    ident = getattr(cobranca, "identificador", None) or f"cobrança {credito.cobranca_id}"
    _movimentar(db, credito, MOV_PIX_CONFIRMADO, f"pix:{credito.cobranca_id}",
                f"Pagamento Pix confirmado pelo Mercado Pago ({ident})", vaga_id=credito.vaga_id)
    _movimentar(db, credito, MOV_GERADO, f"gerado:{credito.cobranca_id}",
                f"Crédito de candidatura gerado: +{_moeda(float(credito.valor))}",
                valor=float(credito.valor), vaga_id=credito.vaga_id)


def vincular(db: Session, credito: models.CandidaturaPaga, vaga_id: int, candidatura_id: int) -> None:
    """Prende o crédito à candidatura (continua no saldo até o dono escolher). Não faz commit."""
    credito.status = VINCULADO
    credito.vaga_utilizada_id = vaga_id
    credito.candidatura_id = candidatura_id
    credito.concluida_em = datetime.utcnow()
    db.flush()
    _movimentar(db, credito, MOV_VINCULADO, f"vinculo:{credito.id}:{vaga_id}:{_seq(db, credito, MOV_VINCULADO)}",
                f"Crédito vinculado à candidatura da vaga #{vaga_id}", vaga_id=vaga_id, candidatura_id=candidatura_id)
    logger.info("[candidatura_vaga] crédito %s vinculado à vaga %s (candidatura %s, freelancer %s)",
                credito.id, vaga_id, candidatura_id, credito.freelancer_id)


def desvincular(db: Session, credito: models.CandidaturaPaga, motivo: str) -> None:
    """Candidatura não escolhida/encerrada: o crédito volta a ficar livre. Não faz commit."""
    vaga_id, candidatura_id = credito.vaga_utilizada_id, credito.candidatura_id
    credito.status = CREDITO
    credito.vaga_utilizada_id = None
    credito.candidatura_id = None
    db.flush()
    _movimentar(db, credito, MOV_LIBERADO, f"liberado:{credito.id}:{vaga_id}:{_seq(db, credito, MOV_LIBERADO)}",
                f"{motivo}: crédito liberado para outra candidatura", vaga_id=vaga_id, candidatura_id=candidatura_id)


def consumir_na_escolha(db: Session, freelancer_id: int, vaga_id: int) -> Optional[models.CandidaturaPaga]:
    """
    Dono escolheu o freelancer: consome o crédito preso a esta vaga (-R$ 3,00), uma única vez.
    Candidatura grátis (30 dias / taxa desligada) não tem crédito: nada a consumir. Não faz commit.
    """
    credito = credito_da_vaga(db, freelancer_id, vaga_id, travar=True)
    if credito is None or credito.status == CONSUMIDO:
        return credito
    if credito.status == CONCLUIDA:
        _registrar_geracao(db, credito)
    candidatura_id = credito.candidatura_id
    credito.status = CONSUMIDO
    credito.consumido_em = datetime.utcnow()
    db.flush()
    _movimentar(db, credito, MOV_CONSUMIDO, f"consumo:{credito.id}:{vaga_id}",
                f"Proprietário escolheu você na vaga #{vaga_id}: crédito consumido (-{_moeda(float(credito.valor))})",
                valor=-float(credito.valor), vaga_id=vaga_id, candidatura_id=candidatura_id)
    logger.info("[candidatura_vaga] crédito %s consumido na vaga %s (freelancer %s)", credito.id, vaga_id, freelancer_id)
    return credito


def consumir_na_confirmacao(db: Session, usuario: models.Usuario, vaga: models.CadeiraAcionada) -> Optional[models.CandidaturaPaga]:
    """
    Freelancer CONFIRMOU a diária: consome UM crédito (-R$ 3,00), uma única vez por vaga.
    Ordem: o crédito preso a esta vaga; um crédito livre; um crédito preso a outra candidatura
    (um pagamento vale para várias candidaturas, mas só para uma confirmação). Sem crédito e
    com cobrança devida: 402 (a rota não faz commit, então a confirmação não acontece).
    Não faz commit.
    """
    from app.vagas_selecao import candidatura_de

    if credito_da_vaga(db, usuario.id, vaga.id, travar=True) is not None:
        return consumir_na_escolha(db, usuario.id, vaga.id)
    if not confirmacao_exige_credito(db, usuario, vaga):
        return None

    credito = credito_disponivel(db, usuario.id, travar=True)
    origem = "livre"
    if credito is None:
        credito = db.query(models.CandidaturaPaga).filter(
            models.CandidaturaPaga.freelancer_id == usuario.id,
            models.CandidaturaPaga.status.in_((VINCULADO, CONCLUIDA)),
        ).order_by(models.CandidaturaPaga.id).with_for_update().first()
        if credito is not None:
            origem = f"da candidatura da vaga #{credito.vaga_utilizada_id}"
    if credito is None:
        raise HTTPException(status_code=402, detail=MENSAGEM_PAGAMENTO_CONFIRMACAO)

    if credito.status == CONCLUIDA:
        _registrar_geracao(db, credito)
    candidatura = candidatura_de(db, vaga.id, usuario.id)
    credito.vaga_utilizada_id = vaga.id  # a devolução (cancelamento do dono) procura por esta vaga
    credito.candidatura_id = candidatura.id if candidatura is not None else None
    credito.status = CONSUMIDO
    credito.consumido_em = datetime.utcnow()
    db.flush()
    _movimentar(db, credito, MOV_CONSUMIDO, f"consumo:{credito.id}:{vaga.id}",
                f"Você confirmou a diária da vaga #{vaga.id}: crédito {origem} consumido "
                f"(-{_moeda(float(credito.valor))})",
                valor=-float(credito.valor), vaga_id=vaga.id, candidatura_id=credito.candidatura_id)
    logger.info("[candidatura_vaga] crédito %s (%s) consumido na confirmação da vaga %s (freelancer %s)",
                credito.id, origem, vaga.id, usuario.id)
    return credito


def devolver_no_cancelamento(db: Session, freelancer_id: int, vaga_id: int) -> Optional[models.CandidaturaPaga]:
    """
    Dono cancelou depois de escolher: devolve ao saldo o crédito consumido nesta vaga (+R$ 3,00),
    uma única vez (o crédito sai da vaga e a chave da movimentação é única). Não faz commit.
    """
    credito = db.query(models.CandidaturaPaga).filter(
        models.CandidaturaPaga.freelancer_id == freelancer_id,
        models.CandidaturaPaga.vaga_utilizada_id == vaga_id,
        models.CandidaturaPaga.status == CONSUMIDO,
    ).with_for_update().first()
    if credito is None:
        # Crédito só vinculado (escolha anterior a esta regra): volta a ficar livre.
        vinculado = credito_da_vaga(db, freelancer_id, vaga_id, travar=True)
        if vinculado is not None:
            if vinculado.status == CONCLUIDA:
                _registrar_geracao(db, vinculado)
            desvincular(db, vinculado, f"Proprietário cancelou a vaga #{vaga_id}")
        return None
    candidatura_id = credito.candidatura_id
    credito.status = CREDITO
    credito.vaga_utilizada_id = None
    credito.candidatura_id = None
    credito.consumido_em = None
    db.flush()
    mov = _movimentar(db, credito, MOV_DEVOLVIDO, f"devolucao:{credito.id}:{vaga_id}",
                      f"Proprietário cancelou a vaga #{vaga_id} depois de escolher você: "
                      f"crédito devolvido (+{_moeda(float(credito.valor))})",
                      valor=float(credito.valor), vaga_id=vaga_id, candidatura_id=candidatura_id)
    if mov is not None:
        db.add(models.Notificacao(
            usuario_id=freelancer_id,
            titulo="Crédito de candidatura devolvido",
            mensagem=(f"O proprietário cancelou a vaga depois de escolher você. Os {_moeda(float(credito.valor))} "
                      "voltaram para o seu saldo e serão usados na sua próxima candidatura."),
            tipo="vaga_credito_devolvido",
            referencia_id=vaga_id,
        ))
    logger.info("[candidatura_vaga] crédito %s devolvido (vaga %s cancelada, freelancer %s)",
                credito.id, vaga_id, freelancer_id)
    return credito


def liberar_creditos_da_vaga(
    db: Session,
    vaga_id: int,
    motivo: str,
    exceto_freelancer_id: Optional[int] = None,
    somente_freelancer_id: Optional[int] = None,
) -> int:
    """Vaga encerrada sem escolher estes candidatos: os créditos presos a ela voltam a ficar livres."""
    q = db.query(models.CandidaturaPaga).filter(
        models.CandidaturaPaga.vaga_utilizada_id == vaga_id,
        models.CandidaturaPaga.status.in_((VINCULADO, CONCLUIDA)),
    )
    if exceto_freelancer_id is not None:
        q = q.filter(models.CandidaturaPaga.freelancer_id != exceto_freelancer_id)
    if somente_freelancer_id is not None:
        q = q.filter(models.CandidaturaPaga.freelancer_id == somente_freelancer_id)
    creditos = q.order_by(models.CandidaturaPaga.id).with_for_update().all()
    for credito in creditos:
        if credito.status == CONCLUIDA:
            _registrar_geracao(db, credito)
        desvincular(db, credito, motivo)
    return len(creditos)


def reconciliar(db: Session, freelancer_id: int) -> None:
    """
    Põe em dia os créditos do freelancer contra o estado real das vagas (rede de segurança para
    vaga expirada, candidatura removida e registros do formato antigo). Idempotente; não faz commit.
    Nunca devolve crédito consumido: devolução só no cancelamento pelo dono.
    """
    from app.routes_on_demand import candidatura_existente
    from app.vagas import STATUS_ABERTA, STATUS_AGUARDANDO_CONFIRMACAO, STATUS_AGUARDANDO_DESBLOQUEIO, STATUS_OCUPADA
    from app.vagas_selecao import STATUS_FORA_DA_DISPUTA

    creditos = db.query(models.CandidaturaPaga).filter(
        models.CandidaturaPaga.freelancer_id == freelancer_id,
    ).order_by(models.CandidaturaPaga.id).with_for_update().all()
    for credito in creditos:
        _registrar_geracao(db, credito)  # registros antigos não tinham histórico
        if credito.status not in (VINCULADO, CONCLUIDA) or not credito.vaga_utilizada_id:
            continue
        vaga = db.query(models.CadeiraAcionada).filter(models.CadeiraAcionada.id == credito.vaga_utilizada_id).first()
        if (vaga is not None and vaga.barbeiro_id == freelancer_id
                and vaga.status in (STATUS_OCUPADA, STATUS_AGUARDANDO_DESBLOQUEIO)):
            consumir_na_escolha(db, freelancer_id, vaga.id)  # escolhido: consome
            continue
        candidatura = candidatura_existente(db, vaga.id, freelancer_id) if vaga is not None else None
        if candidatura is not None and candidatura.status in STATUS_FORA_DA_DISPUTA:
            candidatura = None
        # Aberta ou aguardando a confirmação de um selecionado: a candidatura segue na disputa.
        if vaga is not None and vaga.status in (STATUS_ABERTA, STATUS_AGUARDANDO_CONFIRMACAO) and candidatura is not None:
            if credito.status == CONCLUIDA:
                vincular(db, credito, vaga.id, candidatura.id)
            elif credito.candidatura_id != candidatura.id:
                credito.candidatura_id = candidatura.id
            continue
        if vaga is not None and vaga.status == STATUS_ABERTA:
            motivo = "Candidatura removida"
        else:
            motivo = f"Vaga #{credito.vaga_utilizada_id} encerrada sem escolher você"
        desvincular(db, credito, motivo)


def extrato(db: Session, freelancer_id: int, limite: int = 50) -> dict:
    """Saldo e histórico do freelancer (o app só lê; nenhuma rota altera saldo a pedido do app)."""
    reconciliar(db, freelancer_id)
    db.commit()
    creditos = db.query(models.CandidaturaPaga).filter(
        models.CandidaturaPaga.freelancer_id == freelancer_id,
    ).order_by(models.CandidaturaPaga.id).all()
    livres = [c for c in creditos if c.status == CREDITO]
    vinculados = [c for c in creditos if c.status in (VINCULADO, CONCLUIDA)]
    movimentos = db.query(models.MovimentacaoCreditoCandidatura).filter(
        models.MovimentacaoCreditoCandidatura.freelancer_id == freelancer_id,
    ).order_by(models.MovimentacaoCreditoCandidatura.id.desc()).limit(limite).all()

    def iso(dt):
        return dt.isoformat() + "Z" if dt else None

    return {
        "saldo": saldo(db, freelancer_id),
        "livre": round(sum(float(c.valor) for c in livres), 2),
        "vinculado": round(sum(float(c.valor) for c in vinculados), 2),
        "creditos_livres": len(livres),
        "creditos_vinculados": [
            {"credito_id": c.id, "vaga_id": c.vaga_utilizada_id, "candidatura_id": c.candidatura_id,
             "valor": float(c.valor), "vinculado_em": iso(c.concluida_em)}
            for c in vinculados
        ],
        "movimentos": [
            {"id": m.id, "tipo": m.tipo, "valor": float(m.valor), "saldo_depois": float(m.saldo_depois),
             "descricao": m.descricao, "vaga_id": m.vaga_id, "candidatura_id": m.candidatura_id,
             "criado_em": iso(m.criado_em)}
            for m in movimentos
        ],
    }


# ============================================================
# EFEITO DA COBRANÇA
# ============================================================

def preparar(db: Session, usuario: models.Usuario, dados: dict):
    from app.cobrancas.efeitos import Preparo
    from app.routes_on_demand import candidatura_existente, validar_candidatura

    try:
        vaga_id = int(dados.get("vaga_id"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Vaga inválida")

    if dados.get("confirmacao"):
        return _preparar_confirmacao(db, usuario, vaga_id)

    # Mesmas regras da candidatura: não se cobra de quem não poderia se candidatar.
    vaga, barbearia, _ = validar_candidatura(db, usuario, vaga_id)
    if candidatura_existente(db, vaga.id, usuario.id):
        raise HTTPException(status_code=409, detail="Você já se candidatou a esta vaga.")
    if not exige_pagamento(db, usuario, vaga):
        raise HTTPException(status_code=400, detail="Esta candidatura não tem taxa. Toque em Candidatar-se.")
    reconciliar(db, usuario.id)  # crédito de vaga encerrada volta a ficar livre antes de cobrar
    if tem_credito_no_saldo(db, usuario.id):
        raise HTTPException(
            status_code=409,
            detail="Você já tem crédito de candidatura no saldo. Toque em Candidatar-se para usá-lo.",
        )

    return Preparo(
        valor=VALOR_CANDIDATURA,
        descricao=f"BarberMove - candidatura à vaga de diária - {barbearia.nome or 'Barbearia'}",
        referencia={"vaga_id": vaga.id, "barbearia_id": barbearia.id},
        chave_referencia=f"candidatura:{vaga.id}:{usuario.id}",
    )


def _preparar_confirmacao(db: Session, usuario: models.Usuario, vaga_id: int):
    """Pix de R$ 3,00 para CONFIRMAR uma diária quando o crédito já foi usado em outra confirmação."""
    from app.cobrancas.efeitos import Preparo
    from app.vagas import STATUS_AGUARDANDO_CONFIRMACAO

    from app.routes_on_demand import exigir_freelancer_aprovado

    exigir_freelancer_aprovado(db, usuario.id)
    vaga = db.query(models.CadeiraAcionada).filter(models.CadeiraAcionada.id == vaga_id).first()
    if not vaga or vaga.barbeiro_id != usuario.id:
        raise HTTPException(status_code=404, detail="Vaga não encontrada")
    if vaga.status != STATUS_AGUARDANDO_CONFIRMACAO:
        raise HTTPException(status_code=409, detail="Esta diária não está aguardando a sua confirmação.")
    if credito_da_vaga(db, usuario.id, vaga.id) is not None or not confirmacao_exige_credito(db, usuario, vaga):
        raise HTTPException(status_code=400, detail="Esta confirmação não tem taxa. Toque em CONFIRMAR DIÁRIA.")
    reconciliar(db, usuario.id)
    if tem_credito_no_saldo(db, usuario.id):
        raise HTTPException(status_code=409, detail="Você já tem crédito no saldo. Toque em CONFIRMAR DIÁRIA.")
    barbearia = db.query(models.Barbearia).filter(models.Barbearia.id == vaga.barbearia_id).first()
    return Preparo(
        valor=VALOR_CANDIDATURA,
        descricao=f"BarberMove - confirmação de diária - {(barbearia.nome if barbearia else None) or 'Barbearia'}",
        referencia={"vaga_id": vaga.id, "barbearia_id": vaga.barbearia_id, "confirmacao": True},
        chave_referencia=f"confirmacao:{vaga.id}:{usuario.id}",
    )


def _motivo_vaga_indisponivel(db: Session, freelancer: models.Usuario, vaga: Optional[models.CadeiraAcionada]):
    from app.routes_on_demand import candidatura_existente, freelancer_aprovado

    if not freelancer_aprovado(db, freelancer.id):
        return "Seu perfil não está aprovado pelo BarberMove"

    if not vaga or (vaga.convidado_id is not None and vaga.convidado_id != freelancer.id):
        return "A vaga não foi encontrada"
    if vaga.status != "disponivel" or (vaga.expira_em is not None and vaga.expira_em <= datetime.utcnow()):
        return "A vaga não estava mais disponível quando o pagamento foi confirmado"
    if candidatura_existente(db, vaga.id, freelancer.id):
        return "Você já tinha candidatura nesta vaga"
    return None


def aplicar(db: Session, cobranca: models.Cobranca, ref: dict) -> Optional[str]:
    """
    Pix aprovado: registra a candidatura (ou guarda o crédito). Roda uma vez por cobrança
    (liberado_em, linha travada); cobranca_id único em candidaturas_pagas reforça isso.
    """
    from app.routes_on_demand import registrar_candidatura

    if db.query(models.CandidaturaPaga.id).filter(models.CandidaturaPaga.cobranca_id == cobranca.id).first():
        return "Pagamento já registrado anteriormente; nada aplicado de novo"

    vaga_id = int(ref.get("vaga_id") or 0)
    registro = models.CandidaturaPaga(
        cobranca_id=cobranca.id,
        freelancer_id=cobranca.usuario_id,
        vaga_id=vaga_id,
        valor=round(float(cobranca.valor or 0.0), 2),
        status=CREDITO,
    )
    db.add(registro)
    db.flush()
    # Pix confirmado = crédito de R$ 3,00 no saldo (ainda não consumido; só sai na escolha do dono).
    _registrar_geracao(db, registro, cobranca)

    freelancer = db.query(models.Usuario).filter(models.Usuario.id == cobranca.usuario_id).first()
    vaga = db.query(models.CadeiraAcionada).filter(models.CadeiraAcionada.id == vaga_id).first()
    if ref.get("confirmacao"):
        # Pix da confirmação: o crédito fica livre no saldo e é consumido quando a diária é
        # confirmada (o app confirma sozinho assim que vê o pagamento aprovado).
        registro.observacao = "Pagamento para confirmar diária"
        if freelancer:
            db.add(models.Notificacao(
                usuario_id=freelancer.id,
                titulo="Pagamento confirmado ✅",
                mensagem=("Seu crédito de R$ 3,00 está disponível. Se a diária ainda não aparecer como "
                          "confirmada, toque em CONFIRMAR DIÁRIA."),
                tipo="vaga_credito_candidatura",
                referencia_id=vaga_id or None,
            ))
        logger.info("[candidatura_vaga] %s: crédito para confirmar a vaga %s (freelancer %s)",
                    cobranca.identificador, vaga_id, cobranca.usuario_id)
        return None
    barbearia = (
        db.query(models.Barbearia).filter(models.Barbearia.id == vaga.barbearia_id).first() if vaga else None
    )

    motivo = "Freelancer não encontrado" if not freelancer else _motivo_vaga_indisponivel(db, freelancer, vaga)
    if not motivo and not barbearia:
        motivo = "A barbearia da vaga não foi encontrada"

    if not motivo:
        try:
            with db.begin_nested():
                candidatura = registrar_candidatura(db, freelancer, vaga, barbearia)
            vincular(db, registro, vaga.id, candidatura.id)
            db.add(models.Notificacao(
                usuario_id=freelancer.id,
                titulo="Pagamento confirmado: candidatura enviada ✅",
                mensagem=(
                    f"Sua candidatura à vaga de diária da {barbearia.nome or 'barbearia'} foi enviada ao proprietário. "
                    f"Os {_moeda(float(registro.valor))} ficam como crédito vinculado a ela e só são usados "
                    "se o proprietário escolher você."
                ),
                tipo="vaga_candidatura_paga",
                referencia_id=vaga.id,
            ))
            db.info.setdefault(_CHAVE_AVISOS, []).append({
                "freelancer_id": freelancer.id,
                "freelancer_nome": freelancer.nome,
                "barbearia_id": barbearia.id,
                "vaga_id": vaga.id,
            })
            logger.info("[candidatura_vaga] %s: candidatura %s registrada (vaga %s, freelancer %s)",
                        cobranca.identificador, candidatura.id, vaga.id, freelancer.id)
            return None
        except Exception:
            logger.exception("[candidatura_vaga] %s: falha ao registrar a candidatura; valor vira crédito",
                             cobranca.identificador)
            motivo = "Não foi possível concluir a candidatura"

    registro.observacao = motivo
    if freelancer:
        db.add(models.Notificacao(
            usuario_id=freelancer.id,
            titulo="Pagamento confirmado: crédito guardado",
            mensagem=(
                f"{motivo}. Os R$ {f'{registro.valor:.2f}'.replace('.', ',')} ficaram como crédito: "
                "sua próxima candidatura a uma vaga de diária não será cobrada."
            ),
            tipo="vaga_credito_candidatura",
            referencia_id=vaga_id or None,
        ))
    logger.warning("[candidatura_vaga] %s: %s (vaga %s); crédito guardado para o freelancer %s",
                   cobranca.identificador, motivo, vaga_id, cobranca.usuario_id)
    return f"{motivo}; valor guardado como crédito de candidatura"


# ============================================================
# AVISOS DEPOIS DO COMMIT
# ============================================================

def _retirar_avisos(db: Session) -> list:
    return db.info.pop(_CHAVE_AVISOS, None) or []


async def emitir_avisos(db: Session) -> None:
    """Push + websocket para o dono, das candidaturas liberadas nesta sessão (já commitadas)."""
    from app.realtime import broadcast_event
    from app.routes_on_demand import avisar_dono_por_push

    for aviso in _retirar_avisos(db):
        try:
            barbearia = db.query(models.Barbearia).filter(models.Barbearia.id == aviso["barbearia_id"]).first()
            if barbearia:
                avisar_dono_por_push(db, aviso["freelancer_nome"], barbearia)
            await broadcast_event(
                "cadeira_acionada_candidatura",
                autor_id=aviso["freelancer_id"],
                vaga_id=aviso["vaga_id"],
                barbearia_id=aviso["barbearia_id"],
            )
        except Exception as exc:  # aviso é extra: o dono também recebe a notificação no sino
            logger.warning("[candidatura_vaga] aviso da vaga %s falhou: %s", aviso.get("vaga_id"), exc)


def emitir_avisos_em_thread(db: Session) -> None:
    """Para rotas síncronas (rodam em thread do anyio). Fora disso, só descarta os avisos."""
    if not db.info.get(_CHAVE_AVISOS):
        return
    try:
        import anyio.from_thread

        anyio.from_thread.run(emitir_avisos, db)
    except Exception as exc:
        _retirar_avisos(db)
        logger.debug("[candidatura_vaga] avisos não emitidos fora do loop: %s", exc)

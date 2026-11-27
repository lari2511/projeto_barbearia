"""
Seleção do freelancer numa vaga de diária (2026-11-17).

Fluxo: candidatura -> dono SELECIONA (vaga aguardando_confirmacao; ninguém fica presente) ->
freelancer CONFIRMA (vaga aguardando_desbloqueio = confirmada, aguardando a chegada; o crédito
de R$ 3,00 é consumido aqui) ou RECUSA (vaga volta a aberta; crédito livre). Chegada: fluxo de
sempre (dono desbloqueia a cadeira; com cadeira livre, o freelancer marca PRESENTE na barbearia).

Depois da confirmação: o dono pode "Cancelar seleção" (motivo obrigatório; crédito devolvido uma
vez) e o freelancer pode "Desistir da diária" (crédito NÃO devolvido: regra financeira de
desistência ainda pendente de aprovação). Vaga relâmpago (não diária) segue o fluxo antigo.

Toda ação fica em EventoSelecaoVaga (consulta do ADM).
"""

from datetime import datetime
from typing import Optional, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app import models

# Status da candidatura (CadeiraAcionadaCandidatura.status)
CANDIDATURA_ENVIADA = "CANDIDATURA_ENVIADA"
SELECIONADO_AGUARDANDO_CONFIRMACAO = "SELECIONADO_AGUARDANDO_CONFIRMACAO"
CONFIRMADO = "CONFIRMADO"
RECUSADO_PELO_FREELANCER = "RECUSADO_PELO_FREELANCER"
CANCELADO_PELO_PROPRIETARIO = "CANCELADO_PELO_PROPRIETARIO"
DESISTENCIA_PELO_FREELANCER = "DESISTENCIA_PELO_FREELANCER"
# Candidaturas que o dono não pode (re)selecionar.
STATUS_FORA_DA_DISPUTA = (RECUSADO_PELO_FREELANCER, CANCELADO_PELO_PROPRIETARIO, DESISTENCIA_PELO_FREELANCER)

# Tipos de evento (EventoSelecaoVaga.tipo)
EVENTO_SELECIONADO = "SELECIONADO"
EVENTO_CONFIRMADO = "CONFIRMADO"
EVENTO_RECUSADO = "RECUSADO_PELO_FREELANCER"
EVENTO_CANCELADO = "CANCELADO_PELO_PROPRIETARIO"
EVENTO_DESISTENCIA = "DESISTENCIA_PELO_FREELANCER"

MOTIVOS_CANCELAMENTO = {
    "movimento_baixo": "Movimento abaixo do esperado",
    "imprevisto": "Imprevisto na barbearia",
    "funcionario_proprio": "Funcionário próprio ficará com a vaga",
    "programacao": "Problema na programação da diária",
    "outro": "Outro motivo",
}
# "Recusar vaga" (freelancer selecionado, antes de confirmar a diária).
MOTIVOS_RECUSA = {
    "nao_comparecer": "Não poderei comparecer nesse dia",
    "outra_diaria": "Consegui outra diária",
    "horario": "Horário incompatível",
    "distancia": "Distância ou deslocamento",
    "condicoes": "Condições da diária não atendem à minha disponibilidade",
    "outro": "Outro motivo",
}
TAMANHO_MAXIMO_DETALHE = 500


def _validar_motivo(motivos: dict, motivo: Optional[str], detalhe: Optional[str], acao: str) -> Tuple[str, Optional[str]]:
    codigo = (motivo or "").strip()
    if codigo not in motivos:
        raise HTTPException(status_code=400, detail=f"Informe o motivo {acao}.")
    texto = (detalhe or "").strip()[:TAMANHO_MAXIMO_DETALHE] or None
    if codigo == "outro" and not texto:
        raise HTTPException(status_code=400, detail="Descreva o motivo.")
    return codigo, texto


def validar_motivo_cancelamento(motivo: Optional[str], detalhe: Optional[str]) -> Tuple[str, Optional[str]]:
    """Motivo obrigatório do "Cancelar seleção"; "outro" exige a descrição."""
    return _validar_motivo(MOTIVOS_CANCELAMENTO, motivo, detalhe, "do cancelamento da seleção")


def validar_motivo_recusa(motivo: Optional[str], detalhe: Optional[str]) -> Tuple[str, Optional[str]]:
    """Motivo obrigatório do "Recusar vaga"; "outro" exige a descrição."""
    return _validar_motivo(MOTIVOS_RECUSA, motivo, detalhe, "da recusa")


def texto_motivo(codigo: Optional[str], detalhe: Optional[str], tipo: Optional[str] = None) -> Optional[str]:
    if not codigo:
        return detalhe
    motivos = MOTIVOS_RECUSA if tipo == EVENTO_RECUSADO else MOTIVOS_CANCELAMENTO
    if codigo == "outro":
        return detalhe or motivos["outro"]
    base = motivos.get(codigo, codigo)
    return f"{base} — {detalhe}" if detalhe else base


def candidatura_de(db: Session, vaga_id: int, freelancer_id: int) -> Optional[models.CadeiraAcionadaCandidatura]:
    return db.query(models.CadeiraAcionadaCandidatura).filter(
        models.CadeiraAcionadaCandidatura.vaga_id == vaga_id,
        models.CadeiraAcionadaCandidatura.barbeiro_id == freelancer_id,
    ).first()


def marcar(candidatura: Optional[models.CadeiraAcionadaCandidatura], status: str) -> None:
    if candidatura is not None:
        candidatura.status = status
        candidatura.status_atualizado_em = datetime.utcnow()


def registrar_evento(
    db: Session,
    vaga: models.CadeiraAcionada,
    autor_id: int,
    tipo: str,
    estado_anterior: Optional[str],
    estado_novo: Optional[str],
    freelancer_id: Optional[int],
    candidatura: Optional[models.CadeiraAcionadaCandidatura] = None,
    motivo: Optional[str] = None,
    motivo_detalhe: Optional[str] = None,
    credito_devolvido: Optional[float] = None,
) -> models.EventoSelecaoVaga:
    """Grava o evento na mesma transação da ação (não faz commit)."""
    from app.vagas import dia_da_diaria

    evento = models.EventoSelecaoVaga(
        vaga_id=vaga.id,
        barbearia_id=vaga.barbearia_id,
        freelancer_id=freelancer_id,
        candidatura_id=candidatura.id if candidatura is not None else None,
        autor_id=autor_id,
        tipo=tipo,
        estado_anterior=estado_anterior,
        estado_novo=estado_novo,
        motivo=motivo,
        motivo_detalhe=motivo_detalhe,
        dia_diaria=dia_da_diaria(vaga),
        credito_devolvido=credito_devolvido,
        criado_em=datetime.utcnow(),
    )
    db.add(evento)
    # Histórico de conexões do ADM (confirmação / cancelamento / desistência), mesma transação.
    from app.conexoes_diaria import ao_registrar_evento
    ao_registrar_evento(db, evento, vaga)
    return evento


def texto_dia(vaga: models.CadeiraAcionada) -> str:
    from app.vagas import dia_da_diaria

    dia = dia_da_diaria(vaga)
    return dia.strftime("%d/%m") if dia else "hoje"


def serializar_evento(e: models.EventoSelecaoVaga) -> dict:
    return {
        "id": e.id,
        "vaga_id": e.vaga_id,
        "barbearia_id": e.barbearia_id,
        "freelancer_id": e.freelancer_id,
        "candidatura_id": e.candidatura_id,
        "autor_id": e.autor_id,
        "tipo": e.tipo,
        "estado_anterior": e.estado_anterior,
        "estado_novo": e.estado_novo,
        "motivo": e.motivo,
        "motivo_texto": texto_motivo(e.motivo, e.motivo_detalhe, e.tipo),
        "motivo_detalhe": e.motivo_detalhe,
        "dia_diaria": e.dia_diaria.isoformat() if e.dia_diaria else None,
        "credito_devolvido": e.credito_devolvido,
        "criado_em": e.criado_em.isoformat() + "Z" if e.criado_em else None,
    }

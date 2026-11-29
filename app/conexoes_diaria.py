"""
Histórico de conexões (painel ADM, 2026-11-27): quem se conectou com quem numa diária.

Só monitoramento: nada aqui muda candidatura, seleção, confirmação, crédito ou chat. A linha
nasce quando o freelancer CONFIRMA a diária (mesma transação, via vagas_selecao.registrar_evento)
e depois só muda de status. Uma conexão por (vaga, freelancer): clique repetido em confirmar não
duplica (a rota já devolve cedo, e há UniqueConstraint no banco como última barreira).
"""

from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app import models

CONFIRMADA = "CONFIRMADA"
CANCELADA_PELO_PROPRIETARIO = "CANCELADA_PELO_PROPRIETARIO"
CANCELADA_PELO_FREELANCER = "CANCELADA_PELO_FREELANCER"
# Dono desbloqueou a cadeira, mas o freelancer estava indisponível: a vaga foi encerrada pelo sistema.
ENCERRADA_SEM_CHEGADA = "ENCERRADA_SEM_CHEGADA"
STATUS_CONEXAO = (CONFIRMADA, CANCELADA_PELO_PROPRIETARIO, CANCELADA_PELO_FREELANCER, ENCERRADA_SEM_CHEGADA)

# Status da vaga em que a diária já estava confirmada (cancelar antes disso não é conexão).
_VAGA_CONFIRMADA = ("aguardando_desbloqueio", "ocupada_por_barbeiro")


def conexao_da_vaga(db: Session, vaga_id: int, freelancer_id: Optional[int]) -> Optional[models.ConexaoDiaria]:
    if not freelancer_id:
        return None
    return db.query(models.ConexaoDiaria).filter(
        models.ConexaoDiaria.vaga_id == vaga_id,
        models.ConexaoDiaria.freelancer_id == freelancer_id,
    ).first()


def registrar_confirmacao(
    db: Session,
    vaga: models.CadeiraAcionada,
    freelancer_id: int,
    candidatura_id: Optional[int] = None,
    quando: Optional[datetime] = None,
) -> models.ConexaoDiaria:
    """Cria a conexão (não faz commit). Se já existe, devolve a mesma, sem duplicar."""
    from app.vagas import dia_da_diaria

    existente = conexao_da_vaga(db, vaga.id, freelancer_id)
    if existente is not None:
        return existente

    barbearia = vaga.barbearia or db.query(models.Barbearia).filter(models.Barbearia.id == vaga.barbearia_id).first()
    proprietario = None
    if barbearia is not None and barbearia.usuario_id:
        proprietario = db.query(models.Usuario).filter(models.Usuario.id == barbearia.usuario_id).first()
    freelancer = db.query(models.Usuario).filter(models.Usuario.id == freelancer_id).first()

    conexao = models.ConexaoDiaria(
        vaga_id=vaga.id,
        candidatura_id=candidatura_id,
        barbearia_id=vaga.barbearia_id,
        proprietario_id=barbearia.usuario_id if barbearia is not None else None,
        freelancer_id=freelancer_id,
        barbearia_nome=barbearia.nome if barbearia is not None else None,
        proprietario_nome=proprietario.nome if proprietario is not None else None,
        freelancer_nome=freelancer.nome if freelancer is not None else None,
        cadeira_numero=vaga.cadeira.numero if vaga.cadeira is not None else None,
        dia_diaria=dia_da_diaria(vaga),
        status=CONFIRMADA,
        confirmada_em=quando or datetime.utcnow(),
        atualizado_em=datetime.utcnow(),
    )
    db.add(conexao)
    db.flush()
    return conexao


def registrar_encerramento(
    db: Session,
    vaga_id: int,
    freelancer_id: Optional[int],
    status: str,
    autor_id: Optional[int] = None,
    motivo: Optional[str] = None,
    quando: Optional[datetime] = None,
) -> Optional[models.ConexaoDiaria]:
    """Cancelamento/desistência de uma diária confirmada: muda o status, nunca apaga."""
    conexao = conexao_da_vaga(db, vaga_id, freelancer_id)
    if conexao is None or conexao.status != CONFIRMADA:
        return conexao
    agora = quando or datetime.utcnow()
    conexao.status = status
    conexao.cancelada_em = agora
    conexao.cancelada_por_id = autor_id
    conexao.motivo_cancelamento = (motivo or "")[:600] or None
    conexao.atualizado_em = agora
    return conexao


def registrar_chegada(db: Session, vaga: models.CadeiraAcionada, freelancer_id: int) -> None:
    """Freelancer assumiu a cadeira da diária confirmada (só informativo; status segue CONFIRMADA)."""
    if vaga.tipo_servico != "vaga_diaria":
        return
    conexao = conexao_da_vaga(db, vaga.id, freelancer_id)
    if conexao is not None and conexao.chegada_em is None:
        conexao.chegada_em = datetime.utcnow()
        conexao.atualizado_em = conexao.chegada_em


def ao_registrar_evento(db: Session, evento: models.EventoSelecaoVaga, vaga: models.CadeiraAcionada) -> None:
    """Chamado por vagas_selecao.registrar_evento: espelha confirmação/cancelamento/desistência."""
    from app import vagas_selecao as sel

    if evento.tipo == sel.EVENTO_CONFIRMADO and evento.freelancer_id:
        registrar_confirmacao(db, vaga, evento.freelancer_id, evento.candidatura_id, evento.criado_em)
    elif evento.tipo == sel.EVENTO_CANCELADO and evento.estado_anterior in _VAGA_CONFIRMADA:
        registrar_encerramento(db, vaga.id, evento.freelancer_id, CANCELADA_PELO_PROPRIETARIO, evento.autor_id,
                               sel.texto_motivo(evento.motivo, evento.motivo_detalhe, evento.tipo), evento.criado_em)
    elif evento.tipo == sel.EVENTO_DESISTENCIA:
        registrar_encerramento(db, vaga.id, evento.freelancer_id, CANCELADA_PELO_FREELANCER, evento.autor_id,
                               evento.motivo_detalhe, evento.criado_em)


def preencher_historico(db: Session) -> int:
    """
    Cria as conexões das confirmações que aconteceram antes desta tabela existir, a partir do
    histórico real (eventos_selecao_vaga). Idempotente: confirmação que já tem conexão é pulada.
    Vagas sem evento de confirmação (regra anterior a 17/11) ficam de fora: não há data real.
    """
    from app import vagas_selecao as sel

    criadas = 0
    confirmacoes = db.query(models.EventoSelecaoVaga).filter(
        models.EventoSelecaoVaga.tipo == sel.EVENTO_CONFIRMADO,
        models.EventoSelecaoVaga.freelancer_id.isnot(None),
    ).order_by(models.EventoSelecaoVaga.id).all()
    for ev in confirmacoes:
        if conexao_da_vaga(db, ev.vaga_id, ev.freelancer_id) is not None:
            continue
        vaga = db.query(models.CadeiraAcionada).filter(models.CadeiraAcionada.id == ev.vaga_id).first()
        if vaga is None:
            continue
        conexao = registrar_confirmacao(db, vaga, ev.freelancer_id, ev.candidatura_id, ev.criado_em)
        conexao.dia_diaria = ev.dia_diaria or conexao.dia_diaria
        posteriores = db.query(models.EventoSelecaoVaga).filter(
            models.EventoSelecaoVaga.vaga_id == ev.vaga_id,
            models.EventoSelecaoVaga.freelancer_id == ev.freelancer_id,
            models.EventoSelecaoVaga.id > ev.id,
        ).order_by(models.EventoSelecaoVaga.id).all()
        for pos in posteriores:
            ao_registrar_evento(db, pos, vaga)
        if conexao.status == CONFIRMADA and vaga.status == "ocupada_por_barbeiro" and vaga.barbeiro_id == ev.freelancer_id:
            # Chegou, mas a hora exata não foi gravada na época: usa a última atualização da vaga.
            conexao.chegada_em = vaga.atualizado_em
        criadas += 1
    if criadas:
        db.commit()
    return criadas


def serializar(c: models.ConexaoDiaria) -> dict:
    def iso(d):
        return d.isoformat() + "Z" if d else None

    return {
        "id": c.id,
        "vaga_id": c.vaga_id,
        "candidatura_id": c.candidatura_id,
        "barbearia_id": c.barbearia_id,
        "barbearia_nome": c.barbearia_nome,
        "proprietario_id": c.proprietario_id,
        "proprietario_nome": c.proprietario_nome,
        "freelancer_id": c.freelancer_id,
        "freelancer_nome": c.freelancer_nome,
        "cadeira_numero": c.cadeira_numero,
        "dia_diaria": c.dia_diaria.isoformat() if c.dia_diaria else None,
        "status": c.status,
        "confirmada_em": iso(c.confirmada_em),
        "chegada_em": iso(c.chegada_em),
        "cancelada_em": iso(c.cancelada_em),
        "cancelada_por_id": c.cancelada_por_id,
        "motivo_cancelamento": c.motivo_cancelamento,
        "atualizado_em": iso(c.atualizado_em),
    }


# ---------------------------------------------------------------------------
# Presença da diária (2026-11-29): a confirmação deixa o freelancer PRESENTE na barbearia da
# vaga; a saída (mudar para online/offline, por qualquer caminho) grava saida_em.
# ---------------------------------------------------------------------------

def registrar_presenca(db: Session, vaga: models.CadeiraAcionada, freelancer_id: int) -> None:
    conexao = conexao_da_vaga(db, vaga.id, freelancer_id)
    if conexao is not None and conexao.presenca_em is None:
        conexao.presenca_em = datetime.utcnow()
        conexao.saida_em = None
        conexao.atualizado_em = conexao.presenca_em


def _registrar_saida(session: Session, freelancer_id: int, barbearia_id: int) -> None:
    with session.no_autoflush:
        conexao = session.query(models.ConexaoDiaria).filter(
            models.ConexaoDiaria.freelancer_id == freelancer_id,
            models.ConexaoDiaria.barbearia_id == barbearia_id,
            models.ConexaoDiaria.presenca_em.isnot(None),
            models.ConexaoDiaria.saida_em.is_(None),
        ).order_by(models.ConexaoDiaria.id.desc()).first()
    if conexao is not None:
        conexao.saida_em = datetime.utcnow()
        conexao.atualizado_em = conexao.saida_em


def _ao_gravar(session, flush_context, instances):
    """Presença encerrada ou trocada de barbearia em qualquer fluxo -> saída da diária registrada."""
    from sqlalchemy import inspect as sa_inspect

    for obj in list(session.dirty):
        if not isinstance(obj, models.Usuario) or obj.tipo != "barbeiro":
            continue
        estado = sa_inspect(obj)
        hist_presente = estado.attrs.presente_em_local.history
        hist_barbearia = estado.attrs.barbearia_atual_id.history
        if not hist_presente.has_changes() and not hist_barbearia.has_changes():
            continue
        antes_presente = hist_presente.deleted[0] if hist_presente.deleted else obj.presente_em_local
        antes_barbearia = hist_barbearia.deleted[0] if hist_barbearia.deleted else obj.barbearia_atual_id
        if not antes_presente or not antes_barbearia:
            continue
        saiu = not obj.presente_em_local or obj.barbearia_atual_id != antes_barbearia
        if saiu:
            _registrar_saida(session, obj.id, antes_barbearia)


def ativar_registro_de_saida() -> None:
    from sqlalchemy import event
    from sqlalchemy.orm import Session as _Session

    if not event.contains(_Session, "before_flush", _ao_gravar):
        event.listen(_Session, "before_flush", _ao_gravar)


ativar_registro_de_saida()


# ---------------------------------------------------------------------------
# Avaliações da diária: liberadas na confirmação, 1 de cada lado por diária.
# ---------------------------------------------------------------------------

def conexao_para_avaliar(db: Session, vaga_id: int) -> Optional[models.ConexaoDiaria]:
    """Conexão da diária (só existe depois da confirmação final; cancelada antes não tem)."""
    return db.query(models.ConexaoDiaria).filter(
        models.ConexaoDiaria.vaga_id == vaga_id
    ).order_by(models.ConexaoDiaria.id.desc()).first()

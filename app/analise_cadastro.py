"""
Análise do cadastro pelo ADM: EM_ANALISE -> APROVADO | RECUSADO -> (nova análise) EM_ANALISE.

Recusar NÃO apaga o usuário nem nada dele (refresh_tokens, candidaturas, pagamentos,
conversas): só grava `perfil_recusado_em`, registra o evento e notifica o freelancer.
Antes a recusa era uma exclusão e esbarrava no histórico (409 "já tem histórico no app").

Status derivado (não há coluna de status):
  perfil_aprovado True             -> APROVADO
  perfil_recusado_em preenchido    -> RECUSADO
  senão                            -> EM_ANALISE
"""
from datetime import datetime

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app import models

EM_ANALISE = "EM_ANALISE"
APROVADO = "APROVADO"
RECUSADO = "RECUSADO"

EVENTO_RECUSADO = "RECUSADO"
EVENTO_NOVA_ANALISE = "NOVA_ANALISE"
EVENTO_APROVADO = "APROVADO"

TIPO_NOTIFICACAO_RECUSA = "perfil_recusado"
TITULO_NOTIFICACAO_RECUSA = "Atualização sobre seu cadastro"
MENSAGEM_RECUSA_FREELANCER = (
    "Olá! Agradecemos por querer fazer parte do BarberMove.\n\n"
    "Neste momento, seu cadastro não foi aprovado.\n\n"
    "Mas não desanime! Continue praticando, aperfeiçoando suas técnicas e desenvolvendo suas "
    "habilidades. Estar preparado faz toda a diferença na hora de conquistar novas oportunidades.\n\n"
    "Você poderá atualizar seu perfil e tentar novamente daqui a algum tempo.\n\n"
    "Acreditamos no seu potencial e esperamos receber você em uma próxima oportunidade!\n\n"
    "Equipe BarberMove."
)
MENSAGEM_RECUSA_GERAL = (
    "Olá! Agradecemos por querer fazer parte do BarberMove.\n\n"
    "Neste momento, seu cadastro não foi aprovado. Você poderá atualizar seu perfil e "
    "tentar novamente daqui a algum tempo.\n\n"
    "Equipe BarberMove."
)
MENSAGEM_PERFIL_RECUSADO = (
    "Seu cadastro não foi aprovado neste momento. Atualize seu perfil e solicite uma nova "
    "análise para voltar a ver e se candidatar às vagas."
)


def status_analise(usuario) -> str:
    if usuario.perfil_aprovado is True:
        return APROVADO
    if usuario.perfil_recusado_em is not None:
        return RECUSADO
    return EM_ANALISE


def freelancer_recusado(db: Session, usuario_id: int) -> bool:
    """Lido do banco a cada pedido (nunca do token)."""
    linha = db.query(models.Usuario.perfil_aprovado, models.Usuario.perfil_recusado_em).filter(
        models.Usuario.id == usuario_id).first()
    return bool(linha and linha[0] is not True and linha[1] is not None)


def filtro_nao_recusado():
    return models.Usuario.perfil_recusado_em.is_(None)


def _registrar(db: Session, usuario_id: int, evento: str, admin_id=None, quando=None):
    db.add(models.HistoricoAnaliseCadastro(
        usuario_id=usuario_id, evento=evento, admin_id=admin_id,
        criado_em=quando or datetime.utcnow(),
    ))


def recusar(db: Session, usuario, admin_id) -> bool:
    """
    Marca RECUSADO, registra o evento e cria UMA notificação para o próprio usuário.
    O UPDATE é condicional (só se ainda não aprovado nem recusado): dois cliques ou duas
    abas do ADM ao mesmo tempo -> só um vence, sem notificação duplicada.
    Retorna False quando já estava recusado (nada é feito). Faz commit.
    """
    agora = datetime.utcnow()
    alterados = db.query(models.Usuario).filter(
        models.Usuario.id == usuario.id,
        or_(models.Usuario.perfil_aprovado.is_(None), models.Usuario.perfil_aprovado == False),  # noqa: E712
        models.Usuario.perfil_recusado_em.is_(None),
    ).update({models.Usuario.perfil_recusado_em: agora}, synchronize_session=False)
    if not alterados:
        db.rollback()
        return False
    try:
        _registrar(db, usuario.id, EVENTO_RECUSADO, admin_id, agora)
        db.add(models.Notificacao(
            usuario_id=usuario.id,
            titulo=TITULO_NOTIFICACAO_RECUSA,
            mensagem=MENSAGEM_RECUSA_FREELANCER if usuario.tipo == "barbeiro" else MENSAGEM_RECUSA_GERAL,
            tipo=TIPO_NOTIFICACAO_RECUSA,
            referencia_id=usuario.id,
        ))
        db.commit()
    except Exception:
        db.rollback()  # tudo ou nada: sem status RECUSADO sem a notificação (e vice-versa)
        raise
    db.refresh(usuario)
    return True


def solicitar_nova_analise(db: Session, usuario) -> bool:
    """RECUSADO -> EM_ANALISE. A recusa anterior continua no histórico. Faz commit."""
    alterados = db.query(models.Usuario).filter(
        models.Usuario.id == usuario.id,
        or_(models.Usuario.perfil_aprovado.is_(None), models.Usuario.perfil_aprovado == False),  # noqa: E712
        models.Usuario.perfil_recusado_em.isnot(None),
    ).update({models.Usuario.perfil_recusado_em: None}, synchronize_session=False)
    if not alterados:
        db.rollback()
        return False
    try:
        _registrar(db, usuario.id, EVENTO_NOVA_ANALISE)
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(usuario)
    return True


def registrar_aprovacao(db: Session, usuario, admin_id) -> None:
    """Chamada pelo aprovar (sem commit): limpa uma recusa antiga e registra no histórico."""
    usuario.perfil_recusado_em = None
    _registrar(db, usuario.id, EVENTO_APROVADO, admin_id)


def historico(db: Session, usuario_id: int):
    linhas = db.query(models.HistoricoAnaliseCadastro).filter(
        models.HistoricoAnaliseCadastro.usuario_id == usuario_id
    ).order_by(models.HistoricoAnaliseCadastro.criado_em, models.HistoricoAnaliseCadastro.id).all()
    return [{"evento": h.evento, "criado_em": h.criado_em.isoformat() if h.criado_em else None,
             "admin_id": h.admin_id} for h in linhas]

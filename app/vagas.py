"""
Regras de anúncio de vagas de cadeira (CadeiraAcionada).

Toda vaga fica presa a uma cadeira da barbearia. O limite vem da assinatura (nunca do app):
só há vaga enquanto houver cadeira cadastrada e paga, sem vaga ativa e sem freelancer. Anunciar nunca cria cadeira. Cadeira bloqueada
conta normalmente: anunciar ou escolher freelancer nunca a desbloqueia. Quando a escolha
acontece com a cadeira bloqueada, a vaga fica em "aguardando_desbloqueio" e o freelancer só
assume a cadeira no desbloqueio manual do dono (concluir_selecao_no_desbloqueio).
"""

from datetime import datetime, time, timedelta
from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import (
    AssinaturaBarbearia,
    Barbearia,
    Cadeira,
    CadeiraAcionada,
    CadeiraContratada,
    Chamado,
    Notificacao,
    StatusCadeira,
    Usuario,
)
from app.pagamento_diario import TZ_SP, _utc_naive, agora_sp, fechamento_bloqueante
from app.plan_policy import merge_with_free_test_limit
from app.routes_cadeiras import _assinatura_ativa_e_limite
from app.vencimento_cadeiras import agora_utc

TIPO_VAGA_DIARIA = "vaga_diaria"

# Alcance do anúncio de vaga de diária: o município de São Paulo inteiro, sem raio em km
# (2026-11-06; antes era 8 km). Só barbearias dentro do limite oficial da capital anunciam
# (app/sao_paulo_capital.py), e qualquer freelancer aprovado, de qualquer região, é avisado,
# vê e se candidata. A vaga guarda raio_km=None. Vaga relâmpago, presença na barbearia e
# chamados seguem com os próprios raios.

STATUS_ABERTA = "disponivel"
# Dono selecionou o freelancer; a diária só vale depois que ELE confirmar (2026-11-17).
STATUS_AGUARDANDO_CONFIRMACAO = "aguardando_confirmacao"
# Diária CONFIRMADA pelo freelancer, aguardando a chegada (cadeira bloqueada: o dono
# desbloqueia; cadeira livre: o freelancer marca PRESENTE na barbearia). Nome antigo mantido.
STATUS_AGUARDANDO_DESBLOQUEIO = "aguardando_desbloqueio"
STATUS_CONFIRMADA = STATUS_AGUARDANDO_DESBLOQUEIO
# Freelancer desistiu depois de confirmar: a vaga encerra.
STATUS_DESISTENCIA = "desistencia_freelancer"
STATUS_OCUPADA = "ocupada_por_barbeiro"
STATUS_RESERVADA_CLIENTE = "reservada_por_cliente"
STATUS_CANCELADA = "cancelada"
# Vaga enviada direto que o freelancer convidado recusou: libera a cadeira como a cancelada.
STATUS_RECUSADA = "recusada"

# "vencida" é gravado por verificar_assinatura_ativa quando o vencimento passa.
STATUS_ASSINATURA_POR_CADEIRA = ("ativa", "vencida")


def barbearia_do_dono(db: Session, usuario_id: int) -> Optional[Barbearia]:
    return db.query(Barbearia).filter(Barbearia.usuario_id == usuario_id).order_by(Barbearia.id.asc()).first()


def fim_do_dia_utc() -> datetime:
    """Meia-noite seguinte em Brasília, no formato do banco (UTC sem fuso)."""
    amanha = agora_sp().date() + timedelta(days=1)
    return _utc_naive(datetime.combine(amanha, time.min, tzinfo=TZ_SP))


def dia_da_diaria(vaga: Optional[CadeiraAcionada]):
    """
    Dia (calendário de São Paulo) em que a diária acontece. A diária não tem horário: vale o
    dia em que foi publicada e expira na meia-noite seguinte (fim_do_dia_utc).
    """
    from app.vencimento_cadeiras import para_sp

    if vaga is None:
        return None
    if vaga.expira_em is not None:
        return para_sp(vaga.expira_em - timedelta(seconds=1)).date()
    if vaga.criado_em is not None:
        return para_sp(vaga.criado_em).date()
    return None


def diaria_confirmada_no_dia(db: Session, freelancer_id: int, dia, exceto_vaga_id: Optional[int] = None) -> Optional[CadeiraAcionada]:
    """
    Outra diária CONFIRMADA (aguardando chegada ou já na cadeira) do freelancer no mesmo dia de SP.
    Regra: uma diária confirmada por dia — duas diárias no mesmo dia são horários conflitantes.
    """
    if dia is None:
        return None
    q = db.query(CadeiraAcionada).filter(
        CadeiraAcionada.barbeiro_id == freelancer_id,
        CadeiraAcionada.tipo_servico == TIPO_VAGA_DIARIA,
        CadeiraAcionada.status.in_([STATUS_AGUARDANDO_DESBLOQUEIO, STATUS_OCUPADA]),
    )
    if exceto_vaga_id is not None:
        q = q.filter(CadeiraAcionada.id != exceto_vaga_id)
    for outra in q.all():
        if dia_da_diaria(outra) == dia:
            return outra
    return None


def concluir_chegada_por_presenca(db: Session, freelancer: Usuario, barbearia_id: int) -> Optional[CadeiraAcionada]:
    """
    Freelancer marcou PRESENTE na barbearia (fluxo de chegada de sempre). Se tem diária CONFIRMADA
    ali com a cadeira livre, assume a cadeira agora. Cadeira bloqueada segue esperando o
    desbloqueio do dono (concluir_selecao_no_desbloqueio). Não faz commit.
    """
    vagas = db.query(CadeiraAcionada).filter(
        CadeiraAcionada.barbeiro_id == freelancer.id,
        CadeiraAcionada.barbearia_id == barbearia_id,
        CadeiraAcionada.tipo_servico == TIPO_VAGA_DIARIA,
        CadeiraAcionada.status == STATUS_AGUARDANDO_DESBLOQUEIO,
    ).order_by(CadeiraAcionada.id).all()
    for vaga in vagas:
        if cadeira_esta_bloqueada(vaga.cadeira):
            continue
        if vaga.cadeira and vaga.cadeira.freelancer_id not in (None, freelancer.id):
            continue
        vaga.status = STATUS_OCUPADA
        vaga.atualizado_em = datetime.utcnow()
        aplicar_freelancer_na_cadeira(db, vaga, freelancer.id)
        return vaga
    return None


def validar_presenca_da_diaria(db: Session, freelancer: Usuario, vaga: CadeiraAcionada) -> None:
    """
    Antes de confirmar: a confirmação deixa o freelancer PRESENTE na barbearia da vaga. Nunca em
    duas barbearias ao mesmo tempo e sem largar cliente: com atendimento em aberto em outro lugar,
    a confirmação é recusada (nada muda). Presença limpa em outra barbearia é trocada pela da vaga.
    """
    from app.routes_freelancer_status import STATUS_CHAMADO_ATIVO

    em_aberto = db.query(Chamado).filter(
        Chamado.barbeiro_id == freelancer.id,
        Chamado.status.in_(STATUS_CHAMADO_ATIVO),
        Chamado.barbearia_id != vaga.barbearia_id,
    ).first()
    if em_aberto:
        raise HTTPException(
            status_code=409,
            detail="Você tem atendimento em andamento em outra barbearia. Conclua os atendimentos "
                   "antes de confirmar esta diária.",
        )


def iniciar_presenca_da_diaria(db: Session, freelancer: Usuario, vaga: CadeiraAcionada) -> None:
    """
    Confirmação final da diária: PRESENTE na barbearia da vaga (estivesse online ou offline),
    vinculado à conexão da diária. Cadeira livre já fica com ele; bloqueada segue o desbloqueio do
    dono. Não faz commit (mesma transação da confirmação).
    """
    from app.conexoes_diaria import registrar_presenca
    from app.routes_freelancer_status import liberar_cadeira_do_freelancer

    if freelancer.presente_em_local and freelancer.barbearia_atual_id and freelancer.barbearia_atual_id != vaga.barbearia_id:
        liberar_cadeira_do_freelancer(db, freelancer.id, freelancer.barbearia_atual_id)
    ja_estava_aqui = bool(freelancer.presente_em_local and freelancer.barbearia_atual_id == vaga.barbearia_id)
    freelancer.presente_em_local = True
    freelancer.online_regiao = False
    freelancer.disponivel = True
    freelancer.barbearia_atual_id = vaga.barbearia_id
    if not ja_estava_aqui or freelancer.horario_chegada is None:
        freelancer.horario_chegada = datetime.utcnow()
    freelancer.saida_pendente = None
    registrar_presenca(db, vaga, freelancer.id)
    concluir_chegada_por_presenca(db, freelancer, vaga.barbearia_id)


def encerrar_vinculo_da_diaria_cancelada(db: Session, vaga: CadeiraAcionada, freelancer: Optional[Usuario]) -> dict:
    """
    "Cancelar seleção" de diária JÁ CONFIRMADA: a cadeira da vaga volta a ficar livre na hora e a
    presença criada pela confirmação é encerrada, sem esperar nenhuma ação do freelancer.
    Não faz commit (mesma transação do cancelamento).

    Só mexe no que é desta diária:
    - cadeira: só a cadeira da vaga, e só se estiver com este freelancer;
    - presença: só se nasceu desta diária (conexão com presença aberta) e ele segue presente
      nesta barbearia. Quem já estava presente antes da confirmação continua presente.
    Com cliente na fila/atendimento nesta barbearia, a presença vira saída pendente (termina os
    atendimentos já marcados e sai sozinho, Etapa 7); a cadeira é liberada mesmo assim.
    A saída fica registrada na conexão pelo listener de app/conexoes_diaria.py.
    """
    resultado = {"cadeira_liberada": False, "presenca_encerrada": False, "saida_pendente": False}
    if freelancer is None:
        return resultado

    cadeira = vaga.cadeira
    if cadeira is not None and cadeira.freelancer_id == freelancer.id:
        cadeira.status = StatusCadeira.DISPONIVEL
        cadeira.freelancer_id = None
        cadeira.chamado_id = None
        cadeira.ocupada_em = None
        cadeira.liberada_em = datetime.utcnow()
        resultado["cadeira_liberada"] = True

    from app.conexoes_diaria import conexao_da_vaga
    conexao = conexao_da_vaga(db, vaga.id, freelancer.id)
    presente_aqui = bool(freelancer.presente_em_local and freelancer.barbearia_atual_id == vaga.barbearia_id)
    if not presente_aqui or conexao is None or conexao.presenca_em is None or conexao.saida_em is not None:
        return resultado
    # Já estava presente antes de confirmar (a confirmação não mexeu na chegada): presença independente.
    if freelancer.horario_chegada and freelancer.horario_chegada < conexao.presenca_em - timedelta(seconds=5):
        return resultado

    from app.routes_freelancer_status import contar_atendimentos_ativos
    if contar_atendimentos_ativos(db, freelancer.id, vaga.barbearia_id) > 0:
        freelancer.saida_pendente = "offline"
        freelancer.disponivel = False
        resultado["saida_pendente"] = True
        return resultado

    freelancer.presente_em_local = False
    freelancer.barbearia_atual_id = None
    freelancer.horario_chegada = None
    freelancer.saida_pendente = None
    freelancer.online_regiao = False
    freelancer.disponivel = False
    resultado["presenca_encerrada"] = True
    return resultado


def cadeira_esta_bloqueada(cadeira: Optional[Cadeira]) -> bool:
    return bool(cadeira) and cadeira.status == StatusCadeira.BLOQUEADA


def cadeiras_pagas(db: Session, barbearia: Barbearia) -> int:
    """
    Cadeiras com pagamento válido: assinatura em dia e barbearia sem bloqueio financeiro. Cada
    cadeira tem o próprio ciclo, então uma vencida não invalida as outras que estão pagas.
    """
    if barbearia.bloqueada:
        return 0
    assinatura = db.query(AssinaturaBarbearia).filter(AssinaturaBarbearia.barbearia_id == barbearia.id).first()
    ativa, quantidade = _assinatura_ativa_e_limite(assinatura)
    if not ativa:
        quantidade = _contratadas_em_dia(db, assinatura)
    dono = db.query(Usuario).filter(Usuario.id == barbearia.usuario_id).first()
    return merge_with_free_test_limit(quantidade, usuario=dono, barbearia=barbearia)


def _contratadas_em_dia(db: Session, assinatura: Optional[AssinaturaBarbearia]) -> int:
    """Só o vencimento tira a assinatura de "em dia" aqui: suspensa, cancelada etc. seguem sem cadeira paga."""
    if not assinatura or str(assinatura.status).lower() not in STATUS_ASSINATURA_POR_CADEIRA:
        return 0
    return db.query(CadeiraContratada).filter(
        CadeiraContratada.assinatura_id == assinatura.id,
        CadeiraContratada.ativa.is_(True),
        CadeiraContratada.data_proxima_cobranca >= agora_utc(),  # banco em UTC
    ).count()


def cadeiras_vencidas(db: Session, barbearia: Barbearia) -> int:
    """Cadeiras contratadas com a mensalidade vencida, para o dono entender por que não contam no limite."""
    return db.query(CadeiraContratada).filter(
        CadeiraContratada.barbearia_id == barbearia.id,
        CadeiraContratada.ativa.is_(True),
        CadeiraContratada.data_proxima_cobranca < agora_utc(),
    ).count()


def vagas_ativas(db: Session, barbearia_id: int) -> List[CadeiraAcionada]:
    """Vagas que ainda ocupam uma cadeira da barbearia, da mais recente para a mais antiga."""
    agora = datetime.utcnow()
    vagas = (
        db.query(CadeiraAcionada)
        .filter(
            CadeiraAcionada.barbearia_id == barbearia_id,
            CadeiraAcionada.status.in_([
                STATUS_ABERTA,
                STATUS_AGUARDANDO_CONFIRMACAO,
                STATUS_AGUARDANDO_DESBLOQUEIO,
                STATUS_OCUPADA,
                STATUS_RESERVADA_CLIENTE,
            ]),
        )
        .order_by(CadeiraAcionada.criado_em.desc(), CadeiraAcionada.id.desc())
        .all()
    )

    ativas = []
    freelancers_contados = set()
    for vaga in vagas:
        if vaga.status in (STATUS_ABERTA, STATUS_AGUARDANDO_CONFIRMACAO, STATUS_AGUARDANDO_DESBLOQUEIO):
            ativas.append(vaga)
        elif vaga.status == STATUS_RESERVADA_CLIENTE:
            if vaga.limite_chegada and vaga.limite_chegada > agora:
                ativas.append(vaga)
        elif vaga.barbeiro_id and vaga.barbeiro_id not in freelancers_contados:
            # ocupada_por_barbeiro nunca muda de status: vale enquanto o freelancer continuar
            # na cadeira ou presente na barbearia (concluir um atendimento libera a linha da
            # cadeira, mas ele continua lá).
            freelancer = vaga.barbeiro
            na_cadeira = bool(vaga.cadeira) and vaga.cadeira.freelancer_id == vaga.barbeiro_id
            presente = bool(freelancer) and freelancer.presente_em_local and freelancer.barbearia_atual_id == barbearia_id
            if na_cadeira or presente:
                freelancers_contados.add(vaga.barbeiro_id)
                ativas.append(vaga)
    return ativas


def _cadeiras_da_barbearia(db: Session, barbearia_id: int) -> List[Cadeira]:
    return (
        db.query(Cadeira)
        .filter(Cadeira.barbearia_id == barbearia_id)
        .order_by(Cadeira.numero.asc(), Cadeira.id.asc())
        .all()
    )


def limites_de_anuncio(db: Session, barbearia: Barbearia) -> dict:
    pagas = cadeiras_pagas(db, barbearia)
    ativas = vagas_ativas(db, barbearia.id)
    cadeiras = _cadeiras_da_barbearia(db, barbearia.id)
    ids_com_vaga = {vaga.cadeira_id for vaga in ativas if vaga.cadeira_id}
    livres = [
        cadeira for cadeira in cadeiras
        if cadeira.id not in ids_com_vaga and cadeira.freelancer_id is None and cadeira.chamado_id is None
    ]
    return {
        "cadeiras_pagas": pagas,
        "ativas": ativas,
        "cadeiras": cadeiras,
        "livres": livres,
        "disponiveis": max(0, min(len(livres), pagas - len(ativas))),
    }


def travar_barbearia(db: Session, barbearia_id: int) -> None:
    """
    Serializa até o commit quem altera as vagas da barbearia. É um UPDATE sem efeito porque
    trava a linha no Postgres e a escrita no SQLite (lá o FOR UPDATE é ignorado).
    """
    db.query(Barbearia).filter(Barbearia.id == barbearia_id).update(
        {Barbearia.nome: Barbearia.nome},
        synchronize_session=False,
    )
    db.expire_all()


def reservar_cadeiras(
    db: Session,
    barbearia: Barbearia,
    quantidade: int,
    cadeira_id: Optional[int] = None,
    cadeira_ids: Optional[List[int]] = None,
) -> List[Optional[Cadeira]]:
    """
    Valida o limite já sob a trava e devolve uma cadeira para cada vaga. O chamador cria as
    vagas e faz o commit, liberando a trava. Sem escolha do dono, cadeiras bloqueadas vêm
    primeiro, para não tirar de quem está atendendo uma cadeira que já está em uso.
    """
    escolhidas = [cadeira_id] if cadeira_id is not None else list(dict.fromkeys(cadeira_ids or []))
    travar_barbearia(db, barbearia.id)
    limites = limites_de_anuncio(db, barbearia)

    if limites["cadeiras_pagas"] <= 0:
        raise HTTPException(
            status_code=402,
            detail="Nenhuma cadeira com pagamento válido. Regularize a assinatura para anunciar vagas.",
        )
    if quantidade > limites["disponiveis"]:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Você tem {limites['cadeiras_pagas']} cadeira(s) paga(s) e pode anunciar "
                f"mais {limites['disponiveis']} vaga(s) agora."
            ),
        )

    livres = limites["livres"]
    if escolhidas:
        cadeiras = {c.id: c for c in limites["cadeiras"]}
        for escolhida in escolhidas:
            if escolhida not in cadeiras:
                raise HTTPException(status_code=404, detail="Cadeira não encontrada")
            if cadeiras[escolhida] not in livres:
                raise HTTPException(status_code=409, detail="Esta cadeira já está em uso ou com vaga anunciada")
        return [cadeiras[escolhida] for escolhida in escolhidas]

    livres = sorted(livres, key=lambda c: (c.status != StatusCadeira.BLOQUEADA, c.numero, c.id))
    return livres[:quantidade]


def aplicar_freelancer_na_cadeira(db: Session, vaga: CadeiraAcionada, freelancer_id: int) -> Optional[Usuario]:
    """Freelancer assume a cadeira da vaga: fica presente na barbearia e sai do "disponível na região"."""
    if vaga.cadeira_id:
        cadeira = db.query(Cadeira).filter(Cadeira.id == vaga.cadeira_id).first()
        if cadeira:
            cadeira.status = StatusCadeira.OCUPADA
            cadeira.freelancer_id = freelancer_id
            cadeira.ocupada_em = datetime.utcnow()
            cadeira.liberada_em = None

    freelancer = db.query(Usuario).filter(Usuario.id == freelancer_id).first()
    if freelancer:
        # Já presente nesta barbearia: sentar na cadeira não muda a hora em que ele chegou
        # (ordem da lista de presentes e o encerramento da presença da diária dependem dela).
        ja_presente_aqui = bool(
            freelancer.presente_em_local and freelancer.barbearia_atual_id == vaga.barbearia_id
            and freelancer.horario_chegada
        )
        freelancer.presente_em_local = True
        freelancer.online_regiao = False
        freelancer.disponivel = True
        freelancer.barbearia_atual_id = vaga.barbearia_id
        if not ja_presente_aqui:
            freelancer.horario_chegada = datetime.utcnow()
        freelancer.saida_pendente = None
    # Histórico de conexões do ADM: hora em que o freelancer da diária assumiu a cadeira.
    from app.conexoes_diaria import registrar_chegada
    registrar_chegada(db, vaga, freelancer_id)
    return freelancer


def concluir_selecao_no_desbloqueio(db: Session, cadeira: Cadeira) -> Optional[dict]:
    """
    Chamado depois que o dono desbloqueia a cadeira (já DISPONIVEL e ainda sem commit). Se há
    freelancer escolhido aguardando, ele assume a cadeira agora. Se não puder mais assumir, a
    cadeira segue livre e a vaga é encerrada, para o desbloqueio nunca ficar preso.
    """
    vaga = (
        db.query(CadeiraAcionada)
        .filter(
            CadeiraAcionada.cadeira_id == cadeira.id,
            CadeiraAcionada.status == STATUS_AGUARDANDO_DESBLOQUEIO,
        )
        .first()
    )
    if not vaga:
        return None

    freelancer = db.query(Usuario).filter(Usuario.id == vaga.barbeiro_id).first()
    em_outro_local = bool(freelancer) and freelancer.presente_em_local and freelancer.barbearia_atual_id != vaga.barbearia_id
    indisponivel = (
        not freelancer
        or em_outro_local
        or bool(freelancer.em_atendimento)
        or bool(fechamento_bloqueante(db, freelancer.id))
    )
    barbearia_nome = vaga.barbearia.nome if vaga.barbearia else "A barbearia"
    vaga.atualizado_em = datetime.utcnow()

    if indisponivel:
        vaga.status = STATUS_CANCELADA
        from app import conexoes_diaria
        conexoes_diaria.registrar_encerramento(
            db, vaga.id, vaga.barbeiro_id, conexoes_diaria.ENCERRADA_SEM_CHEGADA,
            motivo="Cadeira desbloqueada com o freelancer indisponível",
        )
        if freelancer:
            db.add(Notificacao(
                usuario_id=freelancer.id,
                titulo="Vaga de cadeira encerrada",
                mensagem=f"{barbearia_nome} liberou a cadeira, mas você estava indisponível e a vaga foi encerrada.",
                tipo="vaga_encerrada",
                referencia_id=vaga.id,
            ))
        return {"freelancer_id": vaga.barbeiro_id, "assumiu": False, "nome": freelancer.nome if freelancer else None}

    vaga.status = STATUS_OCUPADA
    aplicar_freelancer_na_cadeira(db, vaga, freelancer.id)
    db.add(Notificacao(
        usuario_id=freelancer.id,
        titulo="Cadeira liberada para você 💈",
        mensagem=f"{barbearia_nome} desbloqueou a cadeira. Você já pode receber chamados.",
        tipo="vaga_cadeira_liberada",
        referencia_id=vaga.id,
    ))
    return {"freelancer_id": freelancer.id, "assumiu": True, "nome": freelancer.nome}

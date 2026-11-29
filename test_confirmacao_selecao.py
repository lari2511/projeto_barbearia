"""
Diária: o dono SELECIONA, o freelancer CONFIRMA (ou recusa) e o dono pode "Cancelar seleção".

- Seleção não confirma a diária nem deixa o freelancer PRESENTE.
- Confirmação consome o crédito de R$ 3,00; recusa e cancelamento antes da confirmação o
  deixam livre; cancelamento depois da confirmação (ou da chegada) o devolve uma única vez.
- Uma diária confirmada por dia (horário conflitante). Desistência do freelancer não devolve.
- Tudo registrado em EventoSelecaoVaga (consulta do ADM).

Mercado Pago falso + SQLite temporário: nenhum dinheiro real é movimentado.

    .venv/Scripts/python -m pytest test_confirmacao_selecao.py -v
"""

from test_candidatura_paga_pix import (  # noqa: F401
    BASE, PIX, _cenario, _contar, _freelancer, ambiente, sem_rota_externa,
)
from test_anuncio_vagas import _barbearia, _publicar, _usuario
from test_creditos_candidatura import CRED, _assert_consistente, _extrato, _pagar_candidatura
from app import models
from app.database import SessionLocal
from app.vagas_selecao import (
    CANCELADO_PELO_PROPRIETARIO, CONFIRMADO, DESISTENCIA_PELO_FREELANCER, RECUSADO_PELO_FREELANCER,
    SELECIONADO_AGUARDANDO_CONFIRMACAO,
)

ADMIN_EVENTOS = "/admin/api/vagas/eventos-selecao"


def _selecionar(http, loja, vaga_id, fid):
    return http.post(f"{BASE}/{vaga_id}/escolher-freelancer", json={"barbeiro_id": fid}, headers=loja["headers"])


def _confirmar(http, vaga_id, fh):
    return http.post(f"{BASE}/{vaga_id}/confirmar-diaria", headers=fh)


def _recusar(http, vaga_id, fh, motivo="nao_comparecer", detalhe=None):
    corpo = {"motivo": motivo, "motivo_detalhe": detalhe}
    return http.post(f"{BASE}/{vaga_id}/recusar", json=corpo, headers=fh)


def _minhas_selecoes(http, fh):
    r = http.get("/api/v1/vagas/minhas-selecoes", headers=fh)
    assert r.status_code == 200, r.text
    return [v["id"] for v in r.json()]


def _cancelar(http, loja, vaga_id, motivo="imprevisto", detalhe=None, confirmar_chegada=False):
    corpo = {"motivo": motivo, "motivo_detalhe": detalhe, "confirmar_chegada": confirmar_chegada}
    return http.post(f"{BASE}/{vaga_id}/cancelar", json=corpo, headers=loja["headers"])


def _vaga(vaga_id):
    from sqlalchemy.orm import joinedload

    db = SessionLocal()
    try:
        return db.query(models.CadeiraAcionada).options(joinedload(models.CadeiraAcionada.cadeira)).filter(
            models.CadeiraAcionada.id == vaga_id).first()
    finally:
        db.close()


def _usuario_db(uid):
    db = SessionLocal()
    try:
        return db.query(models.Usuario).filter(models.Usuario.id == uid).first()
    finally:
        db.close()


def _status_candidatura(vaga_id, fid):
    db = SessionLocal()
    try:
        c = db.query(models.CadeiraAcionadaCandidatura).filter(
            models.CadeiraAcionadaCandidatura.vaga_id == vaga_id,
            models.CadeiraAcionadaCandidatura.barbeiro_id == fid,
        ).first()
        return c.status if c else None
    finally:
        db.close()


def _notificacoes(uid, tipo):
    db = SessionLocal()
    try:
        return db.query(models.Notificacao).filter(
            models.Notificacao.usuario_id == uid, models.Notificacao.tipo == tipo).all()
    finally:
        db.close()


def _eventos(vaga_id):
    db = SessionLocal()
    try:
        return db.query(models.EventoSelecaoVaga).filter(
            models.EventoSelecaoVaga.vaga_id == vaga_id).order_by(models.EventoSelecaoVaga.id).all()
    finally:
        db.close()


def _candidato_pago(http, mp, email="f1@t.com", vagas=1, loja_email="dono@t.com", cadeira=None):
    """Loja com vaga(s), freelancer fora dos 30 dias com a taxa paga na 1ª vaga."""
    if cadeira is None:
        loja, ids = _cenario(http, vagas=vagas, email=loja_email)
    else:
        loja = _barbearia(loja_email, vagas, status=cadeira)
        ids = _publicar(http, loja, vagas)
    fid, fh = _freelancer(email)
    _pagar_candidatura(http, mp, ids[0], fh)
    return loja, ids, fid, fh


# ---------------------------------------------------------------- seleção / confirmação

def test_selecao_notifica_e_nao_deixa_presente(ambiente):
    """Mesmo com a cadeira LIVRE (antes assumia na hora), a seleção só aguarda a confirmação."""
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp, cadeira=models.StatusCadeira.DISPONIVEL)

    r = _selecionar(http, loja, vaga_id, fid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "aguardando_confirmacao"
    assert _status_candidatura(vaga_id, fid) == SELECIONADO_AGUARDANDO_CONFIRMACAO
    avisos = _notificacoes(fid, "vaga_selecionado_confirmar")
    assert len(avisos) == 1 and "CONFIRMAR DIÁRIA" in avisos[0].mensagem
    u = _usuario_db(fid)
    assert not u.presente_em_local and u.barbearia_atual_id is None
    vaga = _vaga(vaga_id)
    assert vaga.cadeira.freelancer_id is None
    # Freelancer vê a seleção pendente; crédito ainda não consumido.
    selecoes = http.get("/api/v1/vagas/minhas-selecoes", headers=fh).json()
    assert [(s["id"], s["status"]) for s in selecoes] == [(vaga_id, "aguardando_confirmacao")]
    assert _extrato(http, fh)["saldo"] == 3.0


def test_confirmar_confirma_diaria_e_deixa_presente(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp, cadeira=models.StatusCadeira.DISPONIVEL)
    _selecionar(http, loja, vaga_id, fid)

    r = _confirmar(http, vaga_id, fh)
    assert r.status_code == 200, r.text
    # Desde 29/11/2026 a confirmação deixa PRESENTE; cadeira livre já fica com ele (ocupada).
    assert r.json()["status"] == "ocupada_por_barbeiro"
    assert _status_candidatura(vaga_id, fid) == CONFIRMADO
    assert len(_notificacoes(loja["dono_id"], "vaga_confirmada")) == 1
    u = _usuario_db(fid)
    assert u.presente_em_local and u.barbearia_atual_id == loja["id"]
    assert _extrato(http, fh)["saldo"] == 0.0  # crédito consumido na confirmação
    assert _confirmar(http, vaga_id, fh).status_code == 200  # clique repetido: sem efeito
    assert _contar(models.MovimentacaoCreditoCandidatura, freelancer_id=fid, tipo="CREDITO_CONSUMIDO") == 1


def test_recusar_mantem_credito_e_libera_dono(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    outro_id, outro_h = _freelancer("outro@t.com", dias_de_cadastro=2)
    assert http.post(f"{BASE}/{vaga_id}/candidatar-se", headers=outro_h).status_code == 200
    _selecionar(http, loja, vaga_id, fid)

    r = _recusar(http, vaga_id, fh)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "disponivel" and r.json()["barbeiro_id"] is None
    assert _status_candidatura(vaga_id, fid) == RECUSADO_PELO_FREELANCER
    assert len(_notificacoes(loja["dono_id"], "vaga_recusada")) == 1
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0 and ext["livre"] == 3.0  # não consumido, livre para outra vaga

    # Quem recusou sai da lista; o dono escolhe outro candidato.
    candidatos = http.get(f"{BASE}/{vaga_id}/candidatos", headers=loja["headers"]).json()
    assert [c["freelancer_id"] for c in candidatos] == [outro_id]
    assert _selecionar(http, loja, vaga_id, fid).status_code == 409
    assert _selecionar(http, loja, vaga_id, outro_id).status_code == 200


def test_nao_confirma_duas_diarias_no_mesmo_dia(ambiente):
    http, mp = ambiente
    loja_a, (va,) = _cenario(http, email="a@t.com")
    loja_b, (vb,) = _cenario(http, email="b@t.com")
    fid, fh = _freelancer("f1@t.com", dias_de_cadastro=2)  # grátis
    for vaga_id in (va, vb):
        assert http.post(f"{BASE}/{vaga_id}/candidatar-se", headers=fh).status_code == 200
    # Duas seleções pendentes são permitidas.
    assert _selecionar(http, loja_a, va, fid).status_code == 200
    assert _selecionar(http, loja_b, vb, fid).status_code == 200

    assert _confirmar(http, va, fh).status_code == 200
    r = _confirmar(http, vb, fh)
    assert r.status_code == 409 and "já confirmou uma diária" in r.json()["detail"]
    # A outra seleção não é confirmada nem cancelada sozinha: espera a ação do freelancer.
    assert _vaga(vb).status == "aguardando_confirmacao"
    assert _status_candidatura(vb, fid) == SELECIONADO_AGUARDANDO_CONFIRMACAO
    assert _recusar(http, vb, fh).status_code == 200
    # Dono não consegue selecionar quem já confirmou diária no mesmo dia.
    loja_c, (vc,) = _cenario(http, email="c@t.com")
    assert http.post(f"{BASE}/{vc}/candidatar-se", headers=fh).status_code == 200
    assert _selecionar(http, loja_c, vc, fid).status_code == 409


def test_desistencia_atualiza_estados_e_notifica(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    # Antes de confirmar não há o que desistir.
    assert http.post(f"{BASE}/{vaga_id}/desistir-diaria", json={}, headers=fh).status_code == 409
    assert _confirmar(http, vaga_id, fh).status_code == 200

    r = http.post(f"{BASE}/{vaga_id}/desistir-diaria", json={"motivo": "Imprevisto familiar"}, headers=fh)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "desistencia_freelancer"
    assert _status_candidatura(vaga_id, fid) == DESISTENCIA_PELO_FREELANCER
    aviso = _notificacoes(loja["dono_id"], "vaga_desistencia")
    assert len(aviso) == 1 and "Imprevisto familiar" in aviso[0].mensagem
    ev = _eventos(vaga_id)[-1]
    assert ev.tipo == "DESISTENCIA_PELO_FREELANCER" and ev.motivo_detalhe == "Imprevisto familiar"
    assert ev.autor_id == fid and ev.criado_em is not None
    # Crédito NÃO volta automaticamente (regra de desistência pendente de aprovação).
    assert _extrato(http, fh)["saldo"] == 0.0
    assert http.post(f"{BASE}/{vaga_id}/desistir-diaria", json={}, headers=fh).status_code == 200  # repetido
    assert len(_notificacoes(loja["dono_id"], "vaga_desistencia")) == 1
    # A cadeira volta a contar para novos anúncios.
    assert http.get(f"{BASE}/resumo", headers=loja["headers"]).json()["vagas_disponiveis_para_anunciar"] == 1


def test_chegada_cadeira_bloqueada_continua_pelo_desbloqueio(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)  # cadeira bloqueada
    _selecionar(http, loja, vaga_id, fid)
    _confirmar(http, vaga_id, fh)
    cadeira_id = _vaga(vaga_id).cadeira_id

    r = http.put(f"/api/v1/cadeiras/{cadeira_id}/desbloquear", headers=loja["headers"])
    assert r.status_code == 200, r.text
    assert _vaga(vaga_id).status == "ocupada_por_barbeiro"
    u = _usuario_db(fid)
    assert u.presente_em_local and u.barbearia_atual_id == loja["id"]


def test_chegada_cadeira_livre_pelo_status_presente(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp, cadeira=models.StatusCadeira.DISPONIVEL)
    _selecionar(http, loja, vaga_id, fid)
    _confirmar(http, vaga_id, fh)
    # Desde 29/11/2026 a própria confirmação já deixa PRESENTE e assume a cadeira livre.
    assert _vaga(vaga_id).status == "ocupada_por_barbeiro"

    # Marcar PRESENTE de novo na mesma barbearia continua funcionando, sem mudar nada.
    r = http.post(f"/api/v1/freelancer/{fid}/alterar-status",
                  json={"status": "presente", "barbearia_id": loja["id"]}, headers=fh)
    assert r.status_code == 200, r.text
    vaga = _vaga(vaga_id)
    assert vaga.status == "ocupada_por_barbeiro"
    assert vaga.cadeira.freelancer_id == fid
    assert _usuario_db(fid).presente_em_local


# ---------------------------------------------------------------- "Cancelar seleção" (dono)

def test_cancelar_antes_da_confirmacao_preserva_credito(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)

    r = _cancelar(http, loja, vaga_id, motivo="movimento_baixo")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelada"
    assert _status_candidatura(vaga_id, fid) == CANCELADO_PELO_PROPRIETARIO
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0 and ext["livre"] == 3.0
    assert "CREDITO_CONSUMIDO" not in [m["tipo"] for m in ext["movimentos"]]
    aviso = _notificacoes(fid, "vaga_selecao_cancelada")
    assert len(aviso) == 1
    assert "Barbearia dono@t.com" in aviso[0].mensagem and "Movimento abaixo do esperado" in aviso[0].mensagem
    numero = _vaga(vaga_id).cadeira.numero
    assert f"(Cadeira {numero})" in aviso[0].mensagem  # barbearia, cadeira, diária e motivo
    ev = _eventos(vaga_id)[-1]
    assert (ev.tipo, ev.estado_anterior, ev.motivo, ev.credito_devolvido) == (
        "CANCELADO_PELO_PROPRIETARIO", "aguardando_confirmacao", "movimento_baixo", None)
    assert ev.autor_id == loja["dono_id"] and ev.freelancer_id == fid and ev.dia_diaria is not None


def test_cancelar_depois_da_confirmacao_devolve_uma_vez(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    _confirmar(http, vaga_id, fh)
    assert _extrato(http, fh)["saldo"] == 0.0

    r = _cancelar(http, loja, vaga_id, motivo="outro", detalhe="Reforma inesperada")
    assert r.status_code == 200, r.text
    for _ in range(3):  # cliques repetidos / reprocessamento
        assert _cancelar(http, loja, vaga_id, motivo="outro", detalhe="Reforma inesperada").status_code == 409

    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0
    assert _contar(models.MovimentacaoCreditoCandidatura, freelancer_id=fid, tipo="CREDITO_DEVOLVIDO") == 1
    ev = _eventos(vaga_id)[-1]
    assert (ev.estado_anterior, ev.motivo, ev.motivo_detalhe, ev.credito_devolvido) == (
        "aguardando_desbloqueio", "outro", "Reforma inesperada", 3.0)
    aviso = _notificacoes(fid, "vaga_selecao_cancelada")
    assert len(aviso) == 1 and "Reforma inesperada" in aviso[0].mensagem and "R$ 3,00" in aviso[0].mensagem
    assert _contar(models.Cobranca) == 1  # cancelar nunca gera cobrança nova


def test_cancelar_depois_da_chegada_exige_confirmacao_reforcada(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp, cadeira=models.StatusCadeira.DISPONIVEL)
    _selecionar(http, loja, vaga_id, fid)
    _confirmar(http, vaga_id, fh)
    http.post(f"/api/v1/freelancer/{fid}/alterar-status",
              json={"status": "presente", "barbearia_id": loja["id"]}, headers=fh)
    assert _vaga(vaga_id).status == "ocupada_por_barbeiro"

    r = _cancelar(http, loja, vaga_id, motivo="programacao")
    assert r.status_code == 409 and "já confirmou a presença" in r.json()["detail"]
    r = _cancelar(http, loja, vaga_id, motivo="programacao", confirmar_chegada=True)
    assert r.status_code == 200, r.text

    ev = _eventos(vaga_id)[-1]
    assert (ev.estado_anterior, ev.motivo, ev.credito_devolvido) == ("ocupada_por_barbeiro", "programacao", 3.0)
    assert len(_notificacoes(fid, "vaga_selecao_cancelada")) == 1
    assert _extrato(http, fh)["saldo"] == 3.0
    # Desde 29/11: a presença criada pela diária acaba junto com o cancelamento e a cadeira fica livre
    # (sem multa/penalidade). Ver test_cancelamento_libera_cadeira.py.
    u = _usuario_db(fid)
    assert not u.presente_em_local and u.barbearia_atual_id is None


def test_motivo_obrigatorio(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    assert http.post(f"{BASE}/{vaga_id}/cancelar", headers=loja["headers"]).status_code == 400
    assert _cancelar(http, loja, vaga_id, motivo="qualquer").status_code == 400
    assert _cancelar(http, loja, vaga_id, motivo="outro").status_code == 400  # sem descrição
    assert _vaga(vaga_id).status == "aguardando_confirmacao"
    # Vaga aberta (sem selecionado) continua cancelando sem motivo, como antes.
    loja2, (aberta,) = _cenario(http, email="dono2@t.com")
    assert http.post(f"{BASE}/{aberta}/cancelar", headers=loja2["headers"]).status_code == 200


def test_nao_cancela_selecao_de_outra_barbearia(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    intrusa, _ = _cenario(http, email="intrusa@t.com")
    assert _cancelar(http, intrusa, vaga_id).status_code == 403
    assert http.post(f"{BASE}/{vaga_id}/cancelar", json={"motivo": "imprevisto"}, headers=fh).status_code == 403
    assert _vaga(vaga_id).status == "aguardando_confirmacao"
    assert _notificacoes(fid, "vaga_selecao_cancelada") == []


def test_cancelamento_nao_interfere_em_outras_candidaturas(ambiente):
    http, mp = ambiente
    loja, (v1, v2), fid, fh = _candidato_pago(http, mp, vagas=2)
    # Mesmo crédito: a segunda candidatura não paga de novo.
    assert http.post(f"{BASE}/{v2}/candidatar-se", headers=fh).status_code == 200
    _selecionar(http, loja, v1, fid)
    _confirmar(http, v1, fh)
    assert _cancelar(http, loja, v1).status_code == 200

    ext = _assert_consistente(http, fid, fh)
    assert _status_candidatura(v2, fid) == "CANDIDATURA_ENVIADA"  # a outra candidatura segue
    assert _vaga(v2).status == "disponivel"
    assert ext["saldo"] == 3.0 and ext["livre"] == 3.0  # os 3 devolvidos, livres de novo
    assert _contar(models.Cobranca) == 1


def test_admin_consulta_historico_de_selecoes(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    _confirmar(http, vaga_id, fh)
    _cancelar(http, loja, vaga_id, motivo="funcionario_proprio")
    _, admin_h = _usuario("admin", "adm@t.com")

    eventos = http.get(f"{ADMIN_EVENTOS}?vaga_id={vaga_id}", headers=admin_h).json()
    assert [e["tipo"] for e in reversed(eventos)] == ["SELECIONADO", "CONFIRMADO", "CANCELADO_PELO_PROPRIETARIO"]
    cancel = eventos[0]
    assert cancel["motivo_texto"] == "Funcionário próprio ficará com a vaga"
    assert cancel["credito_devolvido"] == 3.0 and cancel["autor_id"] == loja["dono_id"]
    assert cancel["barbearia_nome"] == "Barbearia dono@t.com"
    assert cancel["freelancer_nome"] == _usuario_db(fid).nome
    assert cancel["autor_nome"] == _usuario_db(loja["dono_id"]).nome
    assert cancel["cadeira_numero"] == _vaga(vaga_id).cadeira.numero
    assert cancel["estado_anterior"] == "aguardando_desbloqueio" and cancel["criado_em"]
    assert http.get(ADMIN_EVENTOS, headers=loja["headers"]).status_code == 403
    assert http.get(ADMIN_EVENTOS, headers=fh).status_code == 403


def test_vaga_relampago_segue_fluxo_antigo(ambiente):
    """Não diária: a escolha continua assumindo direto (sem etapa de confirmação)."""
    http, mp = ambiente
    loja = _barbearia("relampago@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    vaga_id = _publicar(http, loja, 1)[0]
    db = SessionLocal()
    try:
        db.query(models.CadeiraAcionada).filter(models.CadeiraAcionada.id == vaga_id).update(
            {models.CadeiraAcionada.tipo_servico: "corte"})
        db.commit()
    finally:
        db.close()
    fid, fh = _freelancer("rel@t.com", dias_de_cadastro=2)
    assert http.post(f"{BASE}/{vaga_id}/candidatar-se", headers=fh).status_code == 200
    r = _selecionar(http, loja, vaga_id, fid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ocupada_por_barbeiro"


# ---------------------------------------------------------------- "Recusar vaga" (freelancer)

def test_recusar_vaga_motivo_notificacao_e_historico(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    assert vaga_id in _minhas_selecoes(http, fh)  # cartão "Você foi escolhido"

    r = _recusar(http, vaga_id, fh, motivo="outro", detalhe="Vou viajar")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "disponivel"  # anúncio continua, dono escolhe outro
    assert vaga_id not in _minhas_selecoes(http, fh)  # cartão some
    assert _status_candidatura(vaga_id, fid) == RECUSADO_PELO_FREELANCER

    aviso = _notificacoes(loja["dono_id"], "vaga_recusada")
    assert len(aviso) == 1
    msg = aviso[0].mensagem
    numero = _vaga(vaga_id).cadeira.numero
    for trecho in (_usuario_db(fid).nome, "Barbearia dono@t.com", f"(Cadeira {numero})", "Motivo: Vou viajar"):
        assert trecho in msg, (trecho, msg)

    ev = _eventos(vaga_id)[-1]
    assert (ev.tipo, ev.estado_anterior, ev.motivo, ev.motivo_detalhe, ev.autor_id) == (
        "RECUSADO_PELO_FREELANCER", "aguardando_confirmacao", "outro", "Vou viajar", fid)
    assert ev.criado_em is not None and ev.credito_devolvido is None

    _, admin_h = _usuario("admin", "adm@t.com")
    adm = http.get(f"{ADMIN_EVENTOS}?vaga_id={vaga_id}&tipo=RECUSADO_PELO_FREELANCER", headers=admin_h).json()
    assert adm[0]["motivo_texto"] == "Vou viajar" and adm[0]["freelancer_nome"] == _usuario_db(fid).nome

    # Crédito não consumido segue livre; nenhuma cobrança nova.
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0 and ext["livre"] == 3.0
    assert "CREDITO_CONSUMIDO" not in [m["tipo"] for m in ext["movimentos"]]
    assert _contar(models.Cobranca) == 1


def test_recusar_vaga_exige_motivo(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    assert http.post(f"{BASE}/{vaga_id}/recusar", headers=fh).status_code == 400
    assert _recusar(http, vaga_id, fh, motivo="qualquer").status_code == 400
    assert _recusar(http, vaga_id, fh, motivo="outro").status_code == 400  # sem descrição
    assert _vaga(vaga_id).status == "aguardando_confirmacao"
    assert _notificacoes(loja["dono_id"], "vaga_recusada") == []
    m = _recusar(http, vaga_id, fh, motivo="distancia")
    assert m.status_code == 200
    assert "Distância ou deslocamento" in _notificacoes(loja["dono_id"], "vaga_recusada")[0].mensagem


def test_recusar_vaga_so_o_proprio_freelancer_e_sem_duplicar(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    outro_id, outro_h = _freelancer("outro@t.com", dias_de_cadastro=2)
    assert http.post(f"{BASE}/{vaga_id}/candidatar-se", headers=outro_h).status_code == 200
    _selecionar(http, loja, vaga_id, fid)

    assert _recusar(http, vaga_id, outro_h).status_code == 404  # seleção de outra conta
    assert http.post(f"{BASE}/{vaga_id}/recusar", json={"motivo": "horario"}, headers=loja["headers"]).status_code == 403
    assert _vaga(vaga_id).status == "aguardando_confirmacao"

    assert _recusar(http, vaga_id, fh).status_code == 200
    for _ in range(3):  # cliques repetidos
        assert _recusar(http, vaga_id, fh).status_code in (404, 409)
    assert len(_notificacoes(loja["dono_id"], "vaga_recusada")) == 1
    assert len([e for e in _eventos(vaga_id) if e.tipo == "RECUSADO_PELO_FREELANCER"]) == 1
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0 and ext["livre"] == 3.0
    # O outro candidato segue na disputa.
    assert _status_candidatura(vaga_id, outro_id) == "CANDIDATURA_ENVIADA"


def test_recusar_vaga_nao_mexe_em_outras_candidaturas_nem_no_chat(ambiente):
    http, mp = ambiente
    loja, (v1, v2), fid, fh = _candidato_pago(http, mp, vagas=2)
    assert http.post(f"{BASE}/{v2}/candidatar-se", headers=fh).status_code == 200  # mesmo crédito
    _selecionar(http, loja, v1, fid)
    _selecionar(http, loja, v2, fid)

    assert _recusar(http, v1, fh).status_code == 200
    assert _vaga(v2).status == "aguardando_confirmacao"
    assert _status_candidatura(v2, fid) == SELECIONADO_AGUARDANDO_CONFIRMACAO
    assert _minhas_selecoes(http, fh) == [v2]
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0  # crédito intacto: recusar não consome
    # Chat da seleção que continua ativa funciona dos dois lados (depois de confirmar).
    assert _confirmar(http, v2, fh).status_code == 200
    chat = f"/api/v1/vagas/{v2}/chat"
    assert http.post(chat, json={"mensagem": "oi"}, headers=fh).status_code == 201
    assert http.get(chat, headers=loja["headers"]).status_code == 200


def test_depois_de_confirmar_recusa_vira_desistencia(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    assert _confirmar(http, vaga_id, fh).status_code == 200

    r = _recusar(http, vaga_id, fh)
    assert r.status_code == 409 and "Desistir da diária" in r.json()["detail"]
    assert _vaga(vaga_id).status == "aguardando_desbloqueio"
    assert _status_candidatura(vaga_id, fid) == CONFIRMADO

    # Fluxo de desistência preservado: encerra, crédito consumido NÃO volta.
    d = http.post(f"{BASE}/{vaga_id}/desistir-diaria", json={"motivo": "Imprevisto"}, headers=fh)
    assert d.status_code == 200, d.text
    assert _status_candidatura(vaga_id, fid) == DESISTENCIA_PELO_FREELANCER
    assert _extrato(http, fh)["saldo"] == 0.0


# ---------------------------------------------------------------- chat só depois da confirmação

def test_chat_so_depois_de_confirmar_a_diaria(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    chat = f"/api/v1/vagas/{vaga_id}/chat"

    # Cartão aparece, mas sem chat; nenhuma rota da conversa responde, para nenhum dos lados.
    cartao = http.get("/api/v1/vagas/minhas-selecoes", headers=fh).json()
    assert [c["id"] for c in cartao] == [vaga_id] and cartao[0]["chat_liberado"] is False
    for headers in (fh, loja["headers"]):
        assert http.get(chat, headers=headers).status_code == 403
        r = http.post(chat, json={"mensagem": "oi"}, headers=headers)
        assert r.status_code == 403 and "confirma a diária" in r.json()["detail"]
        assert http.post(f"{chat}/marcar-lidas", headers=headers).status_code == 403
    assert _contar(models.MensagemVaga) == 0
    assert _extrato(http, fh)["saldo"] == 3.0  # nada consumido ainda

    # Confirmou: chat liberado dos dois lados, notificações como sempre; R$ 3,00 consumidos na confirmação.
    assert _confirmar(http, vaga_id, fh).status_code == 200
    assert http.get("/api/v1/vagas/minhas-selecoes", headers=fh).json()[0]["chat_liberado"] is True
    assert http.post(chat, json={"mensagem": "Chego às 9h"}, headers=fh).status_code == 201
    assert http.post(chat, json={"mensagem": "Combinado"}, headers=loja["headers"]).status_code == 201
    assert len(http.get(chat, headers=fh).json()["mensagens"]) == 2
    assert len(_notificacoes(loja["dono_id"], "vaga_chat")) == 1
    assert _extrato(http, fh)["saldo"] == 0.0

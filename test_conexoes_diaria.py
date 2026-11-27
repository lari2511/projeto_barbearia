"""
Histórico de conexões do ADM (/admin/api/conexoes): uma linha por diária CONFIRMADA pelo
freelancer, criada na confirmação e só atualizada depois (cancelamento, desistência, chegada).

    .venv/Scripts/python -m pytest test_conexoes_diaria.py -v
"""

from datetime import date, timedelta

from test_candidatura_paga_pix import BASE, _contar, ambiente, sem_rota_externa  # noqa: F401
from test_anuncio_vagas import _usuario
from test_confirmacao_selecao import (
    _candidato_pago, _cancelar, _confirmar, _recusar, _selecionar, _usuario_db, _vaga,
)
from app import models
from app.conexoes_diaria import preencher_historico
from app.database import SessionLocal

ADMIN = "/admin/api/conexoes"


def _admin(http):
    return _usuario("admin", "adm@t.com")[1]


def _conexoes(http, admin_h, **filtros):
    r = http.get(ADMIN, params=filtros, headers=admin_h)
    assert r.status_code == 200, r.text
    return r.json()


def test_confirmacao_cria_conexao_unica_com_dados_reais(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    admin_h = _admin(http)
    assert _conexoes(http, admin_h)["itens"] == []  # seleção sozinha não é conexão

    assert _confirmar(http, vaga_id, fh).status_code == 200
    for _ in range(3):  # cliques repetidos em confirmar
        assert _confirmar(http, vaga_id, fh).status_code == 200
    assert _contar(models.ConexaoDiaria) == 1

    dados = _conexoes(http, admin_h)
    (c,) = dados["itens"]
    assert c["vaga_id"] == vaga_id and c["freelancer_id"] == fid
    assert c["barbearia_id"] == loja["id"] and c["proprietario_id"] == loja["dono_id"]
    assert c["barbearia_nome"] == "Barbearia dono@t.com"
    assert c["proprietario_nome"] == _usuario_db(loja["dono_id"]).nome
    assert c["freelancer_nome"] == _usuario_db(fid).nome
    assert c["cadeira_numero"] == _vaga(vaga_id).cadeira.numero
    assert c["status"] == "CONFIRMADA" and c["confirmada_em"] and c["cancelada_em"] is None
    assert dados["contagem"]["CONFIRMADA"] == 1


def test_recusa_nao_gera_conexao(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    assert _recusar(http, vaga_id, fh).status_code == 200
    _cancelar(http, loja, vaga_id)
    assert _contar(models.ConexaoDiaria) == 0


def test_cancelamento_pelo_proprietario_preserva_registro(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    _confirmar(http, vaga_id, fh)
    assert _cancelar(http, loja, vaga_id, motivo="outro", detalhe="Reforma").status_code == 200

    (c,) = _conexoes(http, _admin(http))["itens"]
    assert c["status"] == "CANCELADA_PELO_PROPRIETARIO"
    assert c["cancelada_em"] and c["confirmada_em"] and c["cancelada_por_id"] == loja["dono_id"]
    assert c["motivo_cancelamento"] == "Reforma"


def test_desistencia_vira_cancelada_pelo_freelancer(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    _confirmar(http, vaga_id, fh)
    assert http.post(f"{BASE}/{vaga_id}/desistir-diaria", json={"motivo": "Imprevisto"}, headers=fh).status_code == 200

    (c,) = _conexoes(http, _admin(http))["itens"]
    assert (c["status"], c["cancelada_por_id"], c["motivo_cancelamento"]) == ("CANCELADA_PELO_FREELANCER", fid, "Imprevisto")


def test_chegada_registra_hora_e_cancelamento_depois_atualiza(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp, cadeira=models.StatusCadeira.DISPONIVEL)
    _selecionar(http, loja, vaga_id, fid)
    _confirmar(http, vaga_id, fh)
    http.post(f"/api/v1/freelancer/{fid}/alterar-status",
              json={"status": "presente", "barbearia_id": loja["id"]}, headers=fh)
    admin_h = _admin(http)
    (c,) = _conexoes(http, admin_h)["itens"]
    assert c["status"] == "CONFIRMADA" and c["chegada_em"]

    _cancelar(http, loja, vaga_id, motivo="programacao", confirmar_chegada=True)
    (c,) = _conexoes(http, admin_h)["itens"]
    assert c["status"] == "CANCELADA_PELO_PROPRIETARIO" and c["chegada_em"]


def test_desbloqueio_com_freelancer_indisponivel_encerra(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)  # cadeira bloqueada
    _selecionar(http, loja, vaga_id, fid)
    _confirmar(http, vaga_id, fh)
    db = SessionLocal()
    try:
        db.query(models.Usuario).filter(models.Usuario.id == fid).update({models.Usuario.em_atendimento: True})
        db.commit()
    finally:
        db.close()
    cadeira_id = _vaga(vaga_id).cadeira_id
    assert http.put(f"/api/v1/cadeiras/{cadeira_id}/desbloquear", headers=loja["headers"]).status_code == 200
    assert _vaga(vaga_id).status == "cancelada"
    (c,) = _conexoes(http, _admin(http))["itens"]
    assert c["status"] == "ENCERRADA_SEM_CHEGADA" and c["cancelada_em"]


def test_filtros_por_nome_periodo_e_status(ambiente):
    http, mp = ambiente
    loja, (v1,), f1, fh1 = _candidato_pago(http, mp, email="f1@t.com", loja_email="dono@t.com")
    _selecionar(http, loja, v1, f1)
    _confirmar(http, v1, fh1)
    loja2, (v2,), f2, fh2 = _candidato_pago(http, mp, email="f2@t.com", loja_email="outra@t.com")
    _selecionar(http, loja2, v2, f2)
    _confirmar(http, v2, fh2)
    _cancelar(http, loja2, v2)
    admin_h = _admin(http)

    assert [c["vaga_id"] for c in _conexoes(http, admin_h, barbearia="outra")["itens"]] == [v2]
    nome_f1 = _usuario_db(f1).nome
    assert {c["freelancer_id"] for c in _conexoes(http, admin_h, freelancer=nome_f1)["itens"]} == {f1}
    assert [c["vaga_id"] for c in _conexoes(http, admin_h, status="CONFIRMADA")["itens"]] == [v1]
    dados = _conexoes(http, admin_h, status="CANCELADA_PELO_PROPRIETARIO")
    assert [c["vaga_id"] for c in dados["itens"]] == [v2]
    assert dados["contagem"]["CONFIRMADA"] == 1 and dados["contagem"]["CANCELADA_PELO_PROPRIETARIO"] == 1

    hoje = date.today()
    assert len(_conexoes(http, admin_h, de=(hoje - timedelta(days=2)).isoformat(),
                         ate=(hoje + timedelta(days=2)).isoformat())["itens"]) == 2
    assert _conexoes(http, admin_h, ate=(hoje - timedelta(days=5)).isoformat())["itens"] == []
    assert http.get(ADMIN, params={"de": "27/11"}, headers=admin_h).status_code == 400
    assert http.get(ADMIN, params={"status": "QUALQUER"}, headers=admin_h).status_code == 400


def test_so_admin_acessa(ambiente):
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    assert http.get(ADMIN, headers=loja["headers"]).status_code == 403
    assert http.get(ADMIN, headers=fh).status_code == 403
    assert http.get(ADMIN).status_code == 401


def test_preenchimento_do_historico_e_idempotente(ambiente):
    """Confirmações anteriores à tabela viram conexões a partir de eventos_selecao_vaga, uma vez só."""
    http, mp = ambiente
    loja, (vaga_id,), fid, fh = _candidato_pago(http, mp)
    _selecionar(http, loja, vaga_id, fid)
    _confirmar(http, vaga_id, fh)
    _cancelar(http, loja, vaga_id)
    db = SessionLocal()
    try:
        confirmada_original = db.query(models.ConexaoDiaria).one().confirmada_em
        db.query(models.ConexaoDiaria).delete()  # simula o banco de antes da tabela
        db.commit()
        assert preencher_historico(db) == 1
        assert preencher_historico(db) == 0
        c = db.query(models.ConexaoDiaria).one()
        assert c.status == "CANCELADA_PELO_PROPRIETARIO" and c.confirmada_em == confirmada_original
    finally:
        db.close()

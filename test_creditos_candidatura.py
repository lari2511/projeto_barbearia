"""
Créditos de candidatura (R$ 3,00): o Pix confirmado gera crédito vinculado à candidatura; só é
consumido quando o dono escolhe o freelancer; volta a ficar livre se o dono escolher outro e é
devolvido se o dono cancelar depois de escolher. Tudo idempotente e registrado no histórico.

Mercado Pago falso + SQLite temporário: nenhum dinheiro real é movimentado.

    .venv/Scripts/python -m pytest test_creditos_candidatura.py -v
"""

from datetime import datetime, timedelta

import pytest

# Reusa o ambiente (banco temporário, Mercado Pago falso, taxa ligada) dos testes da taxa.
from test_candidatura_paga_pix import (  # noqa: F401
    BASE, PIX, _cenario, _contar, _freelancer, _webhook, ambiente, sem_rota_externa,
)
from app import models
from app.cobrancas import candidatura_vaga
from app.database import SessionLocal

CRED = f"{PIX}/creditos-candidatura"


def _pagar_candidatura(http, mp, vaga_id, fh):
    """Candidatar-se -> 402 -> Pix -> aprovado -> webhook. Devolve o id do pagamento no MP falso."""
    assert http.post(f"{BASE}/{vaga_id}/candidatar-se", headers=fh).status_code == 402
    r = http.post(f"{PIX}/pix/candidatura-vaga", json={"vaga_id": vaga_id}, headers=fh)
    assert r.status_code == 200, r.text
    pid = max(mp.pagamentos, key=int)
    mp.pagar(pid)
    assert _webhook(http, pid).status_code == 200
    return pid


def _extrato(http, fh):
    r = http.get(CRED, headers=fh)
    assert r.status_code == 200, r.text
    return r.json()


def _escolher(http, loja, vaga_id, fid, fh=None):
    """Dono seleciona; com `fh`, o freelancer também CONFIRMA a diária (é aí que o crédito é consumido)."""
    r = http.post(f"{BASE}/{vaga_id}/escolher-freelancer", json={"barbeiro_id": fid}, headers=loja["headers"])
    if fh is None or r.status_code != 200:
        return r
    return http.post(f"{BASE}/{vaga_id}/confirmar-diaria", headers=fh)


def _cancelar(http, loja, vaga_id):
    """"Cancelar seleção" com o motivo obrigatório."""
    return http.post(f"{BASE}/{vaga_id}/cancelar", json={"motivo": "imprevisto"}, headers=loja["headers"])


def _tipos(extrato):
    return [m["tipo"] for m in reversed(extrato["movimentos"])]


def _assert_consistente(http, fid, fh):
    """Saldo informado = soma do histórico = créditos não consumidos; saldo_depois encadeado."""
    ext = _extrato(http, fh)
    movs = list(reversed(ext["movimentos"]))
    assert round(sum(m["valor"] for m in movs), 2) == ext["saldo"]
    acumulado = 0.0
    for m in movs:
        acumulado = round(acumulado + m["valor"], 2)
        assert m["saldo_depois"] == acumulado, m
    assert ext["saldo"] == round(ext["livre"] + ext["vinculado"], 2)
    db = SessionLocal()
    try:
        assert ext["saldo"] == candidatura_vaga.saldo(db, fid)
    finally:
        db.close()
    return ext


# 1
def test_pix_confirmado_gera_credito_vinculado(ambiente):
    http, mp = ambiente
    loja, (vaga_id,) = _cenario(http)
    fid, fh = _freelancer("f1@t.com")
    _pagar_candidatura(http, mp, vaga_id, fh)

    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0
    assert ext["vinculado"] == 3.0 and ext["livre"] == 0.0
    assert ext["creditos_vinculados"][0]["vaga_id"] == vaga_id
    assert ext["creditos_vinculados"][0]["candidatura_id"]
    assert _tipos(ext) == ["PIX_CONFIRMADO", "CREDITO_GERADO", "CREDITO_VINCULADO"]
    # Candidatura enviada ao dono só depois da confirmação.
    assert _contar(models.CadeiraAcionadaCandidatura, vaga_id=vaga_id, barbeiro_id=fid) == 1


# 2
def test_candidatura_nao_escolhida_mantem_credito(ambiente):
    http, mp = ambiente
    loja, (vaga_id,) = _cenario(http)
    fid, fh = _freelancer("f1@t.com")
    _pagar_candidatura(http, mp, vaga_id, fh)
    for _ in range(3):  # o tempo passa, o app consulta o saldo várias vezes
        ext = _assert_consistente(http, fid, fh)
        assert ext["saldo"] == 3.0 and ext["vinculado"] == 3.0
    assert "CREDITO_CONSUMIDO" not in _tipos(ext)


# 3
def test_escolha_consome_credito(ambiente):
    """Seleção do dono ainda não consome; a confirmação do freelancer consome."""
    http, mp = ambiente
    loja, (vaga_id,) = _cenario(http)
    fid, fh = _freelancer("f1@t.com")
    _pagar_candidatura(http, mp, vaga_id, fh)

    assert _escolher(http, loja, vaga_id, fid).status_code == 200  # só seleciona
    assert _assert_consistente(http, fid, fh)["saldo"] == 3.0
    assert http.post(f"{BASE}/{vaga_id}/confirmar-diaria", headers=fh).status_code == 200
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 0.0
    consumo = [m for m in ext["movimentos"] if m["tipo"] == "CREDITO_CONSUMIDO"]
    assert len(consumo) == 1 and consumo[0]["valor"] == -3.0 and consumo[0]["vaga_id"] == vaga_id
    assert _contar(models.CandidaturaPaga, freelancer_id=fid, status=candidatura_vaga.CONSUMIDO) == 1


# 4
def test_escolher_outro_mantem_credito_dos_demais(ambiente):
    http, mp = ambiente
    loja, (vaga_id, outra_vaga) = _cenario(http, vagas=2)
    a_id, a_h = _freelancer("a@t.com")
    b_id, b_h = _freelancer("b@t.com")
    c_id, c_h = _freelancer("c@t.com")
    for h in (a_h, b_h, c_h):
        _pagar_candidatura(http, mp, vaga_id, h)

    assert _escolher(http, loja, vaga_id, a_id, a_h).status_code == 200
    assert _assert_consistente(http, a_id, a_h)["saldo"] == 0.0
    for fid, h in ((b_id, b_h), (c_id, c_h)):
        ext = _assert_consistente(http, fid, h)
        assert ext["saldo"] == 3.0 and ext["livre"] == 3.0 and ext["vinculado"] == 0.0
        assert _tipos(ext)[-1] == "CREDITO_LIBERADO"

    # O crédito livre serve para a próxima candidatura, sem novo Pix.
    criados = mp.criados
    assert http.post(f"{BASE}/{outra_vaga}/candidatar-se", headers=b_h).status_code == 200
    assert mp.criados == criados
    ext = _assert_consistente(http, b_id, b_h)
    assert ext["vinculado"] == 3.0 and ext["creditos_vinculados"][0]["vaga_id"] == outra_vaga


# 5
def test_cancelar_depois_da_escolha_devolve_credito(ambiente):
    http, mp = ambiente
    loja, (vaga_id,) = _cenario(http)  # cadeira bloqueada: escolha fica aguardando o desbloqueio
    fid, fh = _freelancer("f1@t.com")
    _pagar_candidatura(http, mp, vaga_id, fh)
    assert _escolher(http, loja, vaga_id, fid, fh).status_code == 200
    assert _extrato(http, fh)["saldo"] == 0.0

    assert _cancelar(http, loja, vaga_id).status_code == 200
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0 and ext["livre"] == 3.0
    assert _tipos(ext)[-2:] == ["CREDITO_CONSUMIDO", "CREDITO_DEVOLVIDO"]
    devol = ext["movimentos"][0]
    assert devol["valor"] == 3.0 and devol["vaga_id"] == vaga_id and devol["criado_em"]
    assert _contar(models.Notificacao, usuario_id=fid, tipo="vaga_credito_devolvido") == 1


# 6
def test_cancelamento_repetido_nao_devolve_duas_vezes(ambiente):
    http, mp = ambiente
    loja, (vaga_id,) = _cenario(http)
    fid, fh = _freelancer("f1@t.com")
    _pagar_candidatura(http, mp, vaga_id, fh)
    assert _escolher(http, loja, vaga_id, fid, fh).status_code == 200

    assert _cancelar(http, loja, vaga_id).status_code == 200
    for _ in range(3):
        assert _cancelar(http, loja, vaga_id).status_code == 409
    # Chamada direta repetida da devolução (ex.: retentativa interna) também não duplica.
    db = SessionLocal()
    try:
        assert candidatura_vaga.devolver_no_cancelamento(db, fid, vaga_id) is None
        db.commit()
    finally:
        db.close()

    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0
    assert _contar(models.MovimentacaoCreditoCandidatura, freelancer_id=fid, tipo="CREDITO_DEVOLVIDO") == 1


# 7
def test_webhook_repetido_nao_gera_credito_duplicado(ambiente):
    http, mp = ambiente
    loja, (vaga_id,) = _cenario(http)
    fid, fh = _freelancer("f1@t.com")
    pid = _pagar_candidatura(http, mp, vaga_id, fh)
    for _ in range(5):
        assert _webhook(http, pid).status_code == 200

    assert _contar(models.CandidaturaPaga, freelancer_id=fid) == 1
    assert _contar(models.MovimentacaoCreditoCandidatura, freelancer_id=fid, tipo="CREDITO_GERADO") == 1
    assert _contar(models.MovimentacaoCreditoCandidatura, freelancer_id=fid, tipo="PIX_CONFIRMADO") == 1
    assert _assert_consistente(http, fid, fh)["saldo"] == 3.0


# 8
def test_escolha_repetida_nao_consome_duas_vezes(ambiente):
    http, mp = ambiente
    loja, (vaga_id,) = _cenario(http)
    fid, fh = _freelancer("f1@t.com")
    _pagar_candidatura(http, mp, vaga_id, fh)

    assert _escolher(http, loja, vaga_id, fid, fh).status_code == 200
    for _ in range(3):
        assert _escolher(http, loja, vaga_id, fid).status_code == 409
    db = SessionLocal()
    try:  # consumo chamado de novo (reconciliação / retentativa): sem efeito
        candidatura_vaga.consumir_na_escolha(db, fid, vaga_id)
        candidatura_vaga.reconciliar(db, fid)
        db.commit()
    finally:
        db.close()

    assert _contar(models.MovimentacaoCreditoCandidatura, freelancer_id=fid, tipo="CREDITO_CONSUMIDO") == 1
    assert _assert_consistente(http, fid, fh)["saldo"] == 0.0


# 9
def test_saldo_e_historico_consistentes_no_ciclo_completo(ambiente):
    """Pix -> escolhido -> cancelado (devolvido) -> crédito usado em outra vaga -> outro escolhido (liberado)."""
    http, mp = ambiente
    loja, (v1, v2) = _cenario(http, vagas=2)
    fid, fh = _freelancer("f1@t.com")
    rival_id, rival_h = _freelancer("rival@t.com", dias_de_cadastro=1)  # grátis

    _pagar_candidatura(http, mp, v1, fh)
    assert _escolher(http, loja, v1, fid, fh).status_code == 200
    assert _cancelar(http, loja, v1).status_code == 200
    assert http.post(f"{BASE}/{v2}/candidatar-se", headers=fh).status_code == 200  # usa o crédito devolvido
    assert http.post(f"{BASE}/{v2}/candidatar-se", headers=rival_h).status_code == 200
    assert _escolher(http, loja, v2, rival_id, rival_h).status_code == 200

    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0 and ext["livre"] == 3.0
    assert mp.criados == 1  # um único Pix em todo o ciclo
    assert _tipos(ext) == [
        "PIX_CONFIRMADO", "CREDITO_GERADO", "CREDITO_VINCULADO", "CREDITO_CONSUMIDO",
        "CREDITO_DEVOLVIDO", "CREDITO_VINCULADO", "CREDITO_LIBERADO",
    ]
    # Registro financeiro sobrevive à remoção da candidatura e da vaga.
    db = SessionLocal()
    try:
        db.query(models.CadeiraAcionadaCandidatura).delete()
        db.commit()
    finally:
        db.close()
    assert len(_assert_consistente(http, fid, fh)["movimentos"]) == 7
    # O app não tem como alterar o saldo: a rota é só leitura.
    assert http.post(CRED, json={"saldo": 999}, headers=fh).status_code in (404, 405)
    assert _extrato(http, fh)["saldo"] == 3.0


# 10
def test_30_dias_gratis_continuam_sem_cobranca_nem_credito(ambiente):
    http, mp = ambiente
    loja, (vaga_id,) = _cenario(http)
    fid, fh = _freelancer("novo@t.com", dias_de_cadastro=3)
    assert http.post(f"{BASE}/{vaga_id}/candidatar-se", headers=fh).status_code == 200
    assert _escolher(http, loja, vaga_id, fid, fh).status_code == 200
    assert _cancelar(http, loja, vaga_id).status_code == 200

    assert mp.criados == 0
    assert _contar(models.Cobranca) == 0
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 0.0 and ext["movimentos"] == []  # grátis não vira crédito


def test_vaga_expirada_libera_credito_vinculado(ambiente):
    http, mp = ambiente
    loja, (vaga_id,) = _cenario(http)
    fid, fh = _freelancer("f1@t.com")
    _pagar_candidatura(http, mp, vaga_id, fh)
    db = SessionLocal()
    try:
        db.query(models.CadeiraAcionada).filter(models.CadeiraAcionada.id == vaga_id).update(
            {models.CadeiraAcionada.expira_em: datetime.utcnow() - timedelta(minutes=1)})
        db.commit()
    finally:
        db.close()
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0 and ext["livre"] == 3.0 and _tipos(ext)[-1] == "CREDITO_LIBERADO"


def test_registro_do_formato_antigo_e_convertido(ambiente):
    """Crédito gravado como CONCLUIDA (regra anterior) vira vinculado e entra no histórico, sem duplicar."""
    http, mp = ambiente
    loja, (vaga_id,) = _cenario(http)
    fid, fh = _freelancer("antigo@t.com")
    _pagar_candidatura(http, mp, vaga_id, fh)
    db = SessionLocal()
    try:  # simula a linha como ficava antes desta mudança: status CONCLUIDA e sem histórico
        db.query(models.MovimentacaoCreditoCandidatura).delete()
        db.query(models.CandidaturaPaga).update({models.CandidaturaPaga.status: candidatura_vaga.CONCLUIDA})
        db.commit()
    finally:
        db.close()

    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0 and ext["vinculado"] == 3.0
    assert _escolher(http, loja, vaga_id, fid, fh).status_code == 200
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 0.0
    assert _tipos(ext).count("CREDITO_GERADO") == 1


def test_so_freelancer_consulta_creditos(ambiente):
    http, mp = ambiente
    loja, _ = _cenario(http)
    assert http.get(CRED, headers=loja["headers"]).status_code == 403

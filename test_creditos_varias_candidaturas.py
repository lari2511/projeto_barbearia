"""
Regra de 25/11/2026: um Pix de R$ 3,00 vale para VÁRIAS candidaturas, mas só para UMA confirmação.

- Com crédito no saldo (livre ou preso a outra candidatura) o freelancer se candidata a vagas de
  várias barbearias sem novo Pix.
- Confirmar a diária consome o crédito (como antes). Para confirmar outra diária, novo Pix.
- Dono cancelou depois da confirmação: devolve 1 crédito, uma vez. Desistência: não devolve.

Mercado Pago falso + SQLite temporário: nenhum dinheiro real é movimentado.

    .venv/Scripts/python -m pytest test_creditos_varias_candidaturas.py -v
"""

from datetime import timedelta

from test_candidatura_paga_pix import (  # noqa: F401
    BASE, PIX, _cenario, _contar, _freelancer, _webhook, ambiente, sem_rota_externa,
)
from test_creditos_candidatura import _assert_consistente, _extrato, _pagar_candidatura
from app import models
from app.database import SessionLocal


def _selecionar(http, loja, vaga_id, fid):
    r = http.post(f"{BASE}/{vaga_id}/escolher-freelancer", json={"barbeiro_id": fid}, headers=loja["headers"])
    assert r.status_code == 200, r.text


def _confirmar(http, vaga_id, fh):
    return http.post(f"{BASE}/{vaga_id}/confirmar-diaria", headers=fh)


def _cancelar(http, loja, vaga_id):
    return http.post(f"{BASE}/{vaga_id}/cancelar", json={"motivo": "imprevisto"}, headers=loja["headers"])


def _status(vaga_id):
    db = SessionLocal()
    try:
        return db.query(models.CadeiraAcionada).filter(models.CadeiraAcionada.id == vaga_id).first().status
    finally:
        db.close()


def _mudar_dia(vaga_id, dias):
    """Diária em outro dia (só uma diária confirmada por dia continua valendo)."""
    db = SessionLocal()
    try:
        v = db.query(models.CadeiraAcionada).filter(models.CadeiraAcionada.id == vaga_id).first()
        v.expira_em = v.expira_em + timedelta(days=dias)
        db.commit()
    finally:
        db.close()


def _tres_barbearias(http):
    return [_cenario(http, email=f"dono{i}@t.com") for i in range(3)]


def test_um_pix_varias_candidaturas_em_barbearias_diferentes(ambiente):
    http, mp = ambiente
    (la, (va,)), (lb, (vb,)), (lc, (vc,)) = _tres_barbearias(http)
    fid, fh = _freelancer("f@t.com")

    _pagar_candidatura(http, mp, va, fh)
    for vaga in (vb, vc):
        assert http.post(f"{BASE}/{vaga}/candidatar-se", headers=fh).status_code == 200
    assert _contar(models.Cobranca) == 1  # um único Pix
    assert _contar(models.CadeiraAcionadaCandidatura, barbeiro_id=fid) == 3
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0  # nada consumido enquanto não confirmar


def test_confirmar_consome_e_nova_candidatura_pede_pix(ambiente):
    http, mp = ambiente
    (la, (va,)), (lb, (vb,)), (lc, (vc,)) = _tres_barbearias(http)
    fid, fh = _freelancer("f@t.com")
    _pagar_candidatura(http, mp, va, fh)
    assert http.post(f"{BASE}/{vb}/candidatar-se", headers=fh).status_code == 200

    # Confirma a diária da barbearia B (crédito estava preso à candidatura da A).
    _selecionar(http, lb, vb, fid)
    assert _confirmar(http, vb, fh).status_code == 200
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 0.0
    assert [m["tipo"] for m in ext["movimentos"]].count("CREDITO_CONSUMIDO") == 1

    # Crédito usado: nova candidatura volta a pedir Pix.
    assert http.post(f"{BASE}/{vc}/candidatar-se", headers=fh).status_code == 402


def test_segunda_confirmacao_exige_novo_pix(ambiente):
    http, mp = ambiente
    (la, (va,)), (lb, (vb,)), _ = _tres_barbearias(http)
    fid, fh = _freelancer("f@t.com")
    _pagar_candidatura(http, mp, va, fh)
    assert http.post(f"{BASE}/{vb}/candidatar-se", headers=fh).status_code == 200
    _mudar_dia(vb, 1)

    _selecionar(http, la, va, fid)
    _selecionar(http, lb, vb, fid)
    assert _confirmar(http, va, fh).status_code == 200

    r = _confirmar(http, vb, fh)
    assert r.status_code == 402 and "já foi usado" in r.json()["detail"]
    assert _status(vb) == "aguardando_confirmacao"  # nada gravado

    # Pix da confirmação -> aprovado -> confirma.
    r = http.post(f"{PIX}/pix/candidatura-vaga", json={"vaga_id": vb, "confirmacao": True}, headers=fh)
    assert r.status_code == 200, r.text
    pid = max(mp.pagamentos, key=int)
    mp.pagar(pid)
    assert _webhook(http, pid).status_code == 200
    assert _extrato(http, fh)["saldo"] == 3.0
    assert _confirmar(http, vb, fh).status_code == 200
    assert _status(vb) == "aguardando_desbloqueio"
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 0.0
    assert [m["tipo"] for m in ext["movimentos"]].count("CREDITO_CONSUMIDO") == 2
    assert _contar(models.Cobranca) == 2


def test_pix_de_confirmacao_so_quando_precisa(ambiente):
    http, mp = ambiente
    (la, (va,)), (lb, (vb,)), _ = _tres_barbearias(http)
    fid, fh = _freelancer("f@t.com")
    _pagar_candidatura(http, mp, va, fh)
    assert http.post(f"{BASE}/{vb}/candidatar-se", headers=fh).status_code == 200
    _selecionar(http, lb, vb, fid)
    # Ainda tem crédito: não gera Pix de confirmação.
    r = http.post(f"{PIX}/pix/candidatura-vaga", json={"vaga_id": vb, "confirmacao": True}, headers=fh)
    assert r.status_code in (400, 409)
    # Vaga de outra pessoa / não selecionada: 404.
    outro_id, outro_h = _freelancer("o@t.com")
    assert http.post(f"{PIX}/pix/candidatura-vaga", json={"vaga_id": vb, "confirmacao": True},
                     headers=outro_h).status_code == 404
    assert _contar(models.Cobranca) == 1


def test_cancelamento_do_dono_devolve_uma_vez(ambiente):
    http, mp = ambiente
    (la, (va,)), (lb, (vb,)), _ = _tres_barbearias(http)
    fid, fh = _freelancer("f@t.com")
    _pagar_candidatura(http, mp, va, fh)
    assert http.post(f"{BASE}/{vb}/candidatar-se", headers=fh).status_code == 200
    _selecionar(http, lb, vb, fid)
    assert _confirmar(http, vb, fh).status_code == 200
    assert _extrato(http, fh)["saldo"] == 0.0

    assert _cancelar(http, lb, vb).status_code == 200
    for _ in range(3):
        assert _cancelar(http, lb, vb).status_code == 409
    ext = _assert_consistente(http, fid, fh)
    assert ext["saldo"] == 3.0 and ext["livre"] == 3.0
    assert _contar(models.MovimentacaoCreditoCandidatura, freelancer_id=fid, tipo="CREDITO_DEVOLVIDO") == 1
    # Crédito devolvido volta a servir: candidata-se e confirma sem novo Pix.
    assert http.post(f"{BASE}/{va}/candidatar-se", headers=fh).status_code == 200
    assert _contar(models.Cobranca) == 1


def test_desistencia_do_freelancer_nao_devolve(ambiente):
    http, mp = ambiente
    (la, (va,)), _, _ = _tres_barbearias(http)
    fid, fh = _freelancer("f@t.com")
    _pagar_candidatura(http, mp, va, fh)
    _selecionar(http, la, va, fid)
    assert _confirmar(http, va, fh).status_code == 200
    assert http.post(f"{BASE}/{va}/desistir-diaria", json={"motivo": "x"}, headers=fh).status_code == 200
    assert _extrato(http, fh)["saldo"] == 0.0
    assert _contar(models.MovimentacaoCreditoCandidatura, freelancer_id=fid, tipo="CREDITO_DEVOLVIDO") == 0


def test_candidatura_no_periodo_gratis_confirma_sem_pagar(ambiente):
    http, mp = ambiente
    (la, (va,)), _, _ = _tres_barbearias(http)
    fid, fh = _freelancer("novo@t.com", dias_de_cadastro=2)
    assert http.post(f"{BASE}/{va}/candidatar-se", headers=fh).status_code == 200
    _selecionar(http, la, va, fid)
    assert _confirmar(http, va, fh).status_code == 200
    assert _contar(models.Cobranca) == 0

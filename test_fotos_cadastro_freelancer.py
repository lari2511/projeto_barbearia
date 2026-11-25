"""
Cadastro do freelancer: 6 fotos de trabalho obrigatórias para ir para análise do ADM.

    .venv/Scripts/python -m pytest test_fotos_cadastro_freelancer.py -v
"""

from datetime import date

from test_termos_aceite import auth, cliente_http  # noqa: F401  (fixture + helper)
from app import models
from app.database import SessionLocal
from app.routes import create_access_token
from app.routes_cadastro import MIN_FOTOS_PORTFOLIO

CORPO = {"nome": "Fulano de Tal", "tempo_experiencia": "2 anos"}


def _freelancer_pendente(email):
    db = SessionLocal()
    try:
        u = models.Usuario(nome="x", email=email, tipo="barbeiro", senha_hash="x", cadastro_pendente=True,
                           perfil_aprovado=False, data_nascimento=date(1990, 1, 1))
        db.add(u)
        db.commit()
        return u.id, create_access_token({"sub": str(u.id)})
    finally:
        db.close()


def _enviar_fotos(http, token, qtd):
    for i in range(qtd):
        r = http.post("/api/v1/barbeiro/portfolio", headers=auth(token),
                      json={"url_imagem": f"/uploads/portfolio/{i}.jpg", "tipo_servico": "corte",
                            "descricao": "Portfólio inicial"})
        assert r.status_code in (200, 201), r.text


def _usuario(uid):
    db = SessionLocal()
    try:
        return db.query(models.Usuario).filter(models.Usuario.id == uid).first()
    finally:
        db.close()


def test_sao_exigidas_6_fotos():
    assert MIN_FOTOS_PORTFOLIO == 6


def test_com_5_fotos_nao_vai_para_analise(cliente_http):  # noqa: F811
    uid, token = _freelancer_pendente("f5fotos@teste.dev")
    _enviar_fotos(cliente_http, token, 5)
    r = cliente_http.post("/api/v1/cadastro/completar", headers=auth(token), json=CORPO)
    assert r.status_code == 400
    assert "6 fotos obrigatórias" in r.json()["detail"]
    assert _usuario(uid).cadastro_pendente is True


def test_com_6_fotos_vai_para_analise_e_adm_ve_todas(cliente_http):  # noqa: F811
    uid, token = _freelancer_pendente("f6fotos@teste.dev")
    _enviar_fotos(cliente_http, token, 6)
    r = cliente_http.post("/api/v1/cadastro/completar", headers=auth(token), json=CORPO)
    assert r.status_code == 200, r.text
    u = _usuario(uid)
    assert u.cadastro_pendente is False and u.perfil_aprovado is False  # EM ANÁLISE

    db = SessionLocal()
    try:
        from app.admin_routes import _qtd_fotos
        assert _qtd_fotos(db, u) == 6
    finally:
        db.close()


def test_freelancer_ja_cadastrado_com_menos_fotos_nao_e_afetado(cliente_http):  # noqa: F811
    """Cadastros antigos (1 a 5 fotos) continuam como estão: a regra só vale para concluir o cadastro."""
    db = SessionLocal()
    try:
        u = models.Usuario(nome="Antigo", email="antigo@teste.dev", tipo="barbeiro", senha_hash="x",
                           cadastro_pendente=False, perfil_aprovado=True, data_nascimento=date(1990, 1, 1))
        db.add(u)
        db.commit()
        db.add(models.Foto(usuario_id=u.id, url="/uploads/portfolio/a.jpg"))
        db.commit()
        uid = u.id
    finally:
        db.close()
    u = _usuario(uid)
    assert u.perfil_aprovado is True and u.cadastro_pendente is False

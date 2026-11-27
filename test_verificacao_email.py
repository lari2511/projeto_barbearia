"""
Verificação de e-mail por código (6 dígitos, 10 minutos) no cadastro de freelancer e proprietário.
Nenhum e-mail real é enviado: o envio é substituído e o código fica capturado no teste.

    .venv/Scripts/python -m pytest test_verificacao_email.py -v
"""

from datetime import datetime, timedelta

import pytest

from test_termos_aceite import cliente_http  # noqa: F401  (fixture: app + SQLite temporário)
from app import models, verificacao_email
from app.database import SessionLocal
from app.limite_requisicoes import limpar_limites

ENVIAR = "/api/v1/cadastro/email/enviar-codigo"
VERIFICAR = "/api/v1/cadastro/email/verificar-codigo"
CADASTRO = "/api/v1/cadastro-rapido/"


@pytest.fixture()
def enviados(monkeypatch):
    """Substitui o envio real: guarda {email: [códigos]}."""
    caixa = {}

    def _falso(email, codigo):
        caixa.setdefault(email, []).append(codigo)
        return True

    limpar_limites()
    monkeypatch.setattr(verificacao_email, "_enviar", _falso)
    yield caixa
    limpar_limites()


def _envelhecer(email, segundos):
    """Volta o relógio dos códigos do e-mail (simula tempo passando)."""
    db = SessionLocal()
    try:
        for c in db.query(models.CodigoVerificacaoEmail).filter(models.CodigoVerificacaoEmail.email == email).all():
            c.criado_em -= timedelta(seconds=segundos)
            c.expira_em -= timedelta(seconds=segundos)
        db.commit()
    finally:
        db.close()


def _cadastrar(http, email, tipo="barbearia", comprovante=None):
    corpo = {"email": email, "senha": "123456", "tipo": tipo}
    if tipo == "barbeiro":
        corpo["data_nascimento"] = "1990-01-01"
    if comprovante:
        corpo["verificacao_email"] = comprovante
    return http.post(CADASTRO, json=corpo)


def test_fluxo_completo_codigo_certo_libera_o_cadastro(cliente_http, enviados):  # noqa: F811
    email = "dono@teste.dev"
    r = cliente_http.post(ENVIAR, json={"email": email})
    assert r.status_code == 200 and r.json()["validade_minutos"] == 10
    codigo = enviados[email][-1]
    assert len(codigo) == 6 and codigo.isdigit()

    # Sem confirmar o código, não cria a conta.
    assert _cadastrar(cliente_http, email).status_code == 400

    r = cliente_http.post(VERIFICAR, json={"email": email, "codigo": codigo})
    assert r.status_code == 200 and r.json()["verificado"] is True
    comprovante = r.json()["verificacao_email"]

    r = _cadastrar(cliente_http, email, comprovante=comprovante)
    assert r.status_code == 200, r.text
    db = SessionLocal()
    try:
        u = db.query(models.Usuario).filter(models.Usuario.email == email).first()
        assert u is not None and u.email_verificado is True
        # O código nunca fica guardado em texto.
        assert all(c.codigo_hash != codigo for c in db.query(models.CodigoVerificacaoEmail).all())
    finally:
        db.close()


def test_freelancer_tambem_exige_codigo(cliente_http, enviados):  # noqa: F811
    email = "free@teste.dev"
    assert _cadastrar(cliente_http, email, tipo="barbeiro").status_code == 400
    cliente_http.post(ENVIAR, json={"email": email})
    comp = cliente_http.post(VERIFICAR, json={"email": email, "codigo": enviados[email][-1]}).json()["verificacao_email"]
    assert _cadastrar(cliente_http, email, tipo="barbeiro", comprovante=comp).status_code == 200


def test_cliente_continua_sem_codigo(cliente_http, enviados):  # noqa: F811
    assert _cadastrar(cliente_http, "cli@teste.dev", tipo="cliente").status_code == 200


def test_codigo_errado_e_limite_de_tentativas(cliente_http, enviados):  # noqa: F811
    email = "erra@teste.dev"
    cliente_http.post(ENVIAR, json={"email": email})
    certo = enviados[email][-1]
    errado = "000000" if certo != "000000" else "111111"
    for _ in range(verificacao_email.MAX_TENTATIVAS):
        r = cliente_http.post(VERIFICAR, json={"email": email, "codigo": errado})
        assert r.status_code == 400 and "incorreto" in r.json()["detail"]
    # Estourou as tentativas: nem o código certo vale mais.
    r = cliente_http.post(VERIFICAR, json={"email": email, "codigo": certo})
    assert r.status_code == 400


def test_codigo_expira_em_10_minutos(cliente_http, enviados):  # noqa: F811
    email = "expira@teste.dev"
    cliente_http.post(ENVIAR, json={"email": email})
    codigo = enviados[email][-1]
    _envelhecer(email, 10 * 60 + 1)
    r = cliente_http.post(VERIFICAR, json={"email": email, "codigo": codigo})
    assert r.status_code == 400 and "expirado" in r.json()["detail"]


def test_novo_codigo_invalida_o_antigo_e_respeita_a_espera(cliente_http, enviados):  # noqa: F811
    email = "novo@teste.dev"
    cliente_http.post(ENVIAR, json={"email": email})
    assert cliente_http.post(ENVIAR, json={"email": email}).status_code == 429  # espera de 60 s
    antigo = enviados[email][-1]
    _envelhecer(email, verificacao_email.REENVIO_SEGUNDOS + 1)
    assert cliente_http.post(ENVIAR, json={"email": email}).status_code == 200
    novo = enviados[email][-1]
    if antigo != novo:
        assert cliente_http.post(VERIFICAR, json={"email": email, "codigo": antigo}).status_code == 400
    assert cliente_http.post(VERIFICAR, json={"email": email, "codigo": novo}).status_code == 200


def test_codigo_nao_pode_ser_reutilizado(cliente_http, enviados):  # noqa: F811
    email = "reuso@teste.dev"
    cliente_http.post(ENVIAR, json={"email": email})
    codigo = enviados[email][-1]
    assert cliente_http.post(VERIFICAR, json={"email": email, "codigo": codigo}).status_code == 200
    assert cliente_http.post(VERIFICAR, json={"email": email, "codigo": codigo}).status_code == 400


def test_comprovante_de_outro_email_nao_serve(cliente_http, enviados):  # noqa: F811
    cliente_http.post(ENVIAR, json={"email": "a@teste.dev"})
    comp = cliente_http.post(VERIFICAR, json={"email": "a@teste.dev", "codigo": enviados["a@teste.dev"][-1]}).json()
    assert _cadastrar(cliente_http, "b@teste.dev", comprovante=comp["verificacao_email"]).status_code == 400
    assert _cadastrar(cliente_http, "b@teste.dev", comprovante="falso.token.qualquer").status_code == 400


def test_comprovante_nao_vale_como_login(cliente_http, enviados):  # noqa: F811
    cliente_http.post(ENVIAR, json={"email": "x@teste.dev"})
    comp = cliente_http.post(VERIFICAR, json={"email": "x@teste.dev", "codigo": enviados["x@teste.dev"][-1]}).json()
    r = cliente_http.get("/api/v1/usuarios/perfil-completo", headers={"Authorization": f"Bearer {comp['verificacao_email']}"})
    assert r.status_code == 401


def test_rota_antiga_de_barbearia_tambem_exige(cliente_http, enviados):  # noqa: F811
    r = cliente_http.post("/api/v1/barbearias/", json={
        "nome": "Dono Teste", "email": "antiga@teste.dev", "senha": "123456", "nome_barbearia": "Barbearia Teste",
        "endereco": "Rua A, 1", "cpf": "52998224725"})
    assert r.status_code == 400 and "código" in r.json()["detail"]


def test_email_ja_cadastrado_nao_recebe_codigo(cliente_http, enviados):  # noqa: F811
    _cadastrar(cliente_http, "ja@teste.dev", tipo="cliente")
    assert cliente_http.post(ENVIAR, json={"email": "ja@teste.dev"}).status_code == 400
    assert "ja@teste.dev" not in enviados


def test_falha_no_envio_avisa_e_nao_deixa_codigo_valido(cliente_http, monkeypatch):  # noqa: F811
    limpar_limites()
    monkeypatch.setattr(verificacao_email, "_enviar", lambda email, codigo: False)
    assert cliente_http.post(ENVIAR, json={"email": "falha@teste.dev"}).status_code == 503
    db = SessionLocal()
    try:
        assert all(c.invalidado for c in db.query(models.CodigoVerificacaoEmail).all())
    finally:
        db.close()

"""
30 dias grátis na 1ª cadeira do proprietário novo (app/gratuidade_cadeira.py) e o aviso do Home
(GET /api/v1/cobrancas/gratuidade-cadeira). Cadastro real (cadastro-rápido + completar), SQLite
temporário e Mercado Pago falso.

    .venv/Scripts/python -m pytest test_gratuidade_cadeira.py -v
"""

from datetime import datetime, timedelta, timezone

import pytest

from test_candidatura_paga_pix import ambiente, sem_rota_externa  # noqa: F401
from test_anuncio_vagas import BASE, LAT, LON, _barbearia, _freelancer, _usuario
from app import gratuidade_cadeira, models
from app.database import SessionLocal
from app.vencimento_cadeiras import TZ_SP

ROTA = "/api/v1/cobrancas/gratuidade-cadeira"
PIX = "/api/v1/cobrancas"
SENHA = "123456"


def _telefone(email):
    return "1199" + str(abs(hash(email)) % 10**7).zfill(7)


def _cnpj(email):
    """CNPJ válido (dígitos verificadores certos) e diferente para cada e-mail."""
    base = [int(d) for d in str(abs(hash(email)) % 10**8).zfill(8)] + [0, 0, 0, 1]
    for pesos in ([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]):
        resto = sum(d * p for d, p in zip(base, pesos)) % 11
        base.append(0 if resto < 2 else 11 - resto)
    return "".join(map(str, base))


def _cadastrar_dono(http, email):
    """Cadastro de proprietário como o app faz: cadastro rápido e depois completar o perfil."""
    from app.verificacao_email import emitir_comprovante

    r = http.post("/api/v1/cadastro-rapido/", json={
        "tipo": "barbearia", "email": email, "senha": SENHA, "verificacao_email": emitir_comprovante(email),
    })
    assert r.status_code == 200, r.text
    corpo = r.json()
    headers = {"Authorization": f"Bearer {corpo['access_token']}"}
    r = http.post("/api/v1/cadastro/completar", headers=headers, json={
        "nome": "Dono Teste", "telefone": _telefone(email), "nome_barbearia": "Barbearia Nova",
        "cep": "01001000", "endereco": "Praça da Sé, 1", "cnpj": _cnpj(email),
    })
    assert r.status_code == 200, r.text
    uid = corpo["usuario"]["id"]
    db = SessionLocal()
    try:  # a barbearia precisa estar na capital para anunciar diária (geocodificação fora do teste)
        b = db.query(models.Barbearia).filter(models.Barbearia.usuario_id == uid).first()
        b.latitude, b.longitude = LAT, LON
        db.add(models.Servico(barbearia_id=b.id, nome="Corte", categoria="corte", valor=50.0, duracao_minutos=30, ativo=True))
        db.commit()
        return {"dono_id": uid, "id": b.id, "headers": headers}
    finally:
        db.close()


def _login(http, email):
    r = http.post("/api/v1/login/barbearia/", data={"username": email, "password": SENHA})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _situacao(http, headers):
    r = http.get(ROTA, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _anunciar(http, loja):
    return http.post(f"{BASE}/anunciar", json={"percentual_freelancer": 50, "quantidade": 1}, headers=loja["headers"])


def _envelhecer(dono_id, tempo):
    """Volta no tempo tudo o que a gratuidade gravou (equivale a `tempo` depois do cadastro)."""
    db = SessionLocal()
    try:
        g = db.query(models.GratuidadeCadeira).filter(models.GratuidadeCadeira.usuario_id == dono_id).one()
        g.cadastro_concluido_em -= tempo
        g.inicio_em -= tempo
        g.fim_em -= tempo
        c = db.query(models.CadeiraContratada).filter(models.CadeiraContratada.id == g.cadeira_contratada_id).one()
        c.data_contratacao -= tempo
        c.data_proxima_cobranca -= tempo
        db.commit()
    finally:
        db.close()


def _gratuidade(dono_id):
    db = SessionLocal()
    try:
        return db.query(models.GratuidadeCadeira).filter(models.GratuidadeCadeira.usuario_id == dono_id).first()
    finally:
        db.close()


def _contar(modelo, **filtros):
    db = SessionLocal()
    try:
        return db.query(modelo).filter_by(**filtros).count()
    finally:
        db.close()


# 1 e 2 ----------------------------------------------------------------------------------------

def test_cadastro_concluido_libera_a_primeira_cadeira(ambiente):
    http, _ = ambiente
    antes = datetime.utcnow()
    loja = _cadastrar_dono(http, "novo@t.com")
    g = _gratuidade(loja["dono_id"])
    assert g is not None and g.status == gratuidade_cadeira.STATUS_GRATUITO
    assert antes - timedelta(seconds=2) <= g.inicio_em <= datetime.utcnow() + timedelta(seconds=2)
    assert g.fim_em - g.inicio_em == timedelta(days=30)
    assert g.cadastro_concluido_em == g.inicio_em

    db = SessionLocal()
    try:
        cadeira = db.query(models.CadeiraContratada).filter(models.CadeiraContratada.id == g.cadeira_contratada_id).one()
        assert cadeira.origem_contratacao == "gratuidade_lancamento"
        assert cadeira.valor_mensal == 47.90 and cadeira.ativa
        assert cadeira.data_proxima_cobranca == g.fim_em
        assert db.query(models.Cadeira).filter(models.Cadeira.barbearia_id == loja["id"]).count() == 1
        assert db.query(models.Cobranca).count() == 0  # nada cobrado
        assert db.query(models.FaturaAssinatura).count() == 0
    finally:
        db.close()


def test_so_conclusao_do_cadastro_concede_e_so_uma_vez(ambiente):
    http, _ = ambiente
    from app.verificacao_email import emitir_comprovante

    r = http.post("/api/v1/cadastro-rapido/", json={
        "tipo": "barbearia", "email": "pend@t.com", "senha": SENHA, "verificacao_email": emitir_comprovante("pend@t.com"),
    })
    assert r.status_code == 200
    uid = r.json()["usuario"]["id"]
    assert _gratuidade(uid) is None  # cadastro ainda pendente

    loja = _cadastrar_dono(http, "duas@t.com")
    fim = _gratuidade(loja["dono_id"]).fim_em
    # Completar de novo (editar dados) não concede outra cadeira nem mexe no prazo.
    r = http.post("/api/v1/cadastro/completar", headers=loja["headers"], json={
        "nome": "Outro Nome", "telefone": _telefone("duas@t.com"), "nome_barbearia": "Outro Nome", "cep": "01001000", "endereco": "Rua B, 2", "cnpj": _cnpj("duas@t.com"),
    })
    assert r.status_code == 200, r.text
    assert _gratuidade(loja["dono_id"]).fim_em == fim
    assert _contar(models.GratuidadeCadeira) == 1
    assert _contar(models.CadeiraContratada, barbearia_id=loja["id"]) == 1


def test_conceder_repetido_e_idempotente(ambiente):
    http, _ = ambiente
    loja = _cadastrar_dono(http, "rep@t.com")
    db = SessionLocal()
    try:
        u = db.query(models.Usuario).get(loja["dono_id"])
        for _ in range(3):
            gratuidade_cadeira.conceder(db, u)
        db.commit()
    finally:
        db.close()
    assert _contar(models.CadeiraContratada, barbearia_id=loja["id"]) == 1


def test_dono_que_ja_tinha_cadeira_paga_nao_ganha(ambiente):
    http, _ = ambiente
    loja = _barbearia("antigo@t.com", 0)
    db = SessionLocal()
    try:
        from app.routes_assinaturas import aplicar_contratacao_cadeiras
        b = db.query(models.Barbearia).get(loja["id"])
        aplicar_contratacao_cadeiras(db, b, 1, "pix")
        db.commit()
        u = db.query(models.Usuario).get(loja["dono_id"])
        assert gratuidade_cadeira.conceder(db, u) is None
        db.commit()
    finally:
        db.close()
    assert _contar(models.GratuidadeCadeira) == 0
    assert _situacao(http, loja["headers"]) == {"tem_gratuidade": False, "dias_gratuitos": 30, "valor_primeira_cadeira": 47.9}


# 3, 4 e 5 -------------------------------------------------------------------------------------

def test_home_mostra_30_dias_e_anuncia_sem_pagar(ambiente):
    http, _ = ambiente
    loja = _cadastrar_dono(http, "home@t.com")
    s = _situacao(http, loja["headers"])
    assert s["tem_gratuidade"] and s["status"] == "GRATUITO"
    assert s["dias_restantes"] == 30 and s["ultimo_dia"] is False and s["pagamento_em_dia"] is True
    fim_sp = _gratuidade(loja["dono_id"]).fim_em.replace(tzinfo=timezone.utc).astimezone(TZ_SP)
    assert s["fim_texto"] == fim_sp.strftime("%d/%m/%Y às %H:%M")

    r = _anunciar(http, loja)
    assert r.status_code == 201, r.text
    assert _contar(models.Cobranca) == 0


@pytest.mark.parametrize("passados,restam,ultimo", [
    (timedelta(days=10), 20, False),
    (timedelta(days=20), 10, False),
    (timedelta(days=25), 5, False),
    (timedelta(days=29, hours=1), 1, True),
])
def test_contador_diminui(ambiente, passados, restam, ultimo):
    http, _ = ambiente
    loja = _cadastrar_dono(http, "conta@t.com")
    _envelhecer(loja["dono_id"], passados)
    s = _situacao(http, loja["headers"])
    assert s["status"] == "GRATUITO" and s["dias_restantes"] == restam and s["ultimo_dia"] is ultimo


def test_seleciona_e_cancela_selecao_na_cadeira_gratis(ambiente):
    http, _ = ambiente
    loja = _cadastrar_dono(http, "sel@t.com")
    vaga_id = _anunciar(http, loja).json()["publicadas"][0]
    fid, fh = _freelancer("f@t.com")
    assert http.post(f"{BASE}/{vaga_id}/candidatar-se", headers=fh).status_code == 200
    r = http.post(f"{BASE}/{vaga_id}/escolher-freelancer", json={"barbeiro_id": fid}, headers=loja["headers"])
    assert r.status_code == 200, r.text
    r = http.post(f"{BASE}/{vaga_id}/cancelar", json={"motivo": "outro", "motivo_detalhe": "teste"}, headers=loja["headers"])
    assert r.status_code == 200, r.text
    # Cadeira liberada de novo: pode anunciar outra vaga ainda no período grátis.
    assert _anunciar(http, loja).status_code == 201


# 6 --------------------------------------------------------------------------------------------

def test_sair_e_entrar_mantem_o_beneficio(ambiente):
    http, _ = ambiente
    loja = _cadastrar_dono(http, "volta@t.com")
    _envelhecer(loja["dono_id"], timedelta(days=12))
    antes = _situacao(http, loja["headers"])
    headers = _login(http, "volta@t.com")
    depois = _situacao(http, headers)
    assert depois["fim"] == antes["fim"] and depois["dias_restantes"] == 18
    assert _contar(models.GratuidadeCadeira) == 1


# 7, 8, 9 e 10 ---------------------------------------------------------------------------------

def test_depois_de_30_dias_expira_e_nao_anuncia(ambiente):
    http, _ = ambiente
    loja = _cadastrar_dono(http, "fim@t.com")
    _envelhecer(loja["dono_id"], timedelta(days=30, minutes=1))
    s = _situacao(http, loja["headers"])
    assert s["status"] == "EXPIRADO" and s["dias_restantes"] == 0 and s["pagamento_em_dia"] is False
    assert s["valor_mensalidade_devida"] == 47.90 and s["valor_primeira_cadeira"] == 47.90
    assert _gratuidade(loja["dono_id"]).status == "EXPIRADO"

    r = _anunciar(http, loja)
    assert r.status_code == 402, r.text
    # Nenhuma cobrança automática: sem Pix gerado pelo dono, nada foi cobrado.
    assert _contar(models.Cobranca) == 0 and _contar(models.FaturaAssinatura) == 0
    # Histórico preservado: a cadeira contratada e a linha física continuam lá.
    assert _contar(models.CadeiraContratada, barbearia_id=loja["id"]) == 1
    assert _contar(models.Cadeira, barbearia_id=loja["id"]) == 1


def test_vaga_anunciada_na_gratuidade_continua_no_historico(ambiente):
    http, _ = ambiente
    loja = _cadastrar_dono(http, "hist@t.com")
    assert _anunciar(http, loja).status_code == 201
    _envelhecer(loja["dono_id"], timedelta(days=31))
    assert _contar(models.CadeiraAcionada, barbearia_id=loja["id"]) == 1


def test_pix_de_47_90_converte_em_assinatura(ambiente):
    http, mp = ambiente
    loja = _cadastrar_dono(http, "paga@t.com")
    _envelhecer(loja["dono_id"], timedelta(days=31))
    assert _anunciar(http, loja).status_code == 402

    r = http.post(f"{PIX}/pix/mensalidade", headers=loja["headers"])
    assert r.status_code in (200, 201), r.text
    cobranca = r.json()
    assert cobranca["valor"] == 47.90
    # Pix gerado mas não pago: segue sem cadeira.
    assert _anunciar(http, loja).status_code == 402

    mp.pagar("700001")
    assert http.get(f"{PIX}/{cobranca['identificador']}", headers=loja["headers"]).json()["status"] == "PAGO"
    s = _situacao(http, loja["headers"])
    assert s["status"] == "CONVERTIDO" and s["pagamento_em_dia"] is True
    assert _gratuidade(loja["dono_id"]).convertido_em is not None
    assert _anunciar(http, loja).status_code == 201


def test_segunda_cadeira_continua_com_o_preco_da_tabela(ambiente):
    """A gratuidade é só da 1ª: a próxima cadeira custa R$ 37,90 (2ª posição), como antes."""
    http, _ = ambiente
    loja = _cadastrar_dono(http, "segunda@t.com")
    r = http.get(f"{PIX}/cadeiras/orcamento", params={"cadeiras_ativas": 2}, headers=loja["headers"])
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["cadeiras_atuais"] == 1
    assert [round(i["valor"], 2) for i in corpo["itens"]][:1] == [37.90]


def test_so_proprietario(ambiente):
    http, _ = ambiente
    _, fh = _usuario("barbeiro", "fr@t.com")
    _, ch = _usuario("cliente", "cl@t.com")
    assert http.get(ROTA, headers=fh).status_code == 403
    assert http.get(ROTA, headers=ch).status_code == 403

"""
Diária (29/11/2026): a confirmação final deixa o freelancer PRESENTE na barbearia da vaga e
libera, ao mesmo tempo, AVALIAR BARBEARIA (freelancer) e AVALIAR FREELANCER (proprietário).
Sair (online/offline) encerra a presença e grava a saída, sem tirar as avaliações.

    .venv/Scripts/python -m pytest test_diaria_presenca_avaliacoes.py -v
"""
from datetime import datetime

from test_anuncio_vagas import (  # noqa: F401
    BASE, _barbearia, _chamar, _freelancer, _publicar, _usuario, http, sem_rota_externa,
)
from app import models
from app.database import SessionLocal

AVAL = "/api/v1/avaliacoes"


def _db(fn):
    db = SessionLocal()
    try:
        return fn(db)
    finally:
        db.close()


def _u(uid):
    return _db(lambda db: db.get(models.Usuario, uid))


def _conexao(vaga_id):
    return _db(lambda db: db.query(models.ConexaoDiaria).filter(models.ConexaoDiaria.vaga_id == vaga_id).first())


def _ate_selecao(http, loja, freelancer):
    vaga = _publicar(http, loja, 1)[0]
    fid, fh = freelancer
    assert http.post(f"{BASE}/{vaga}/candidatar-se", headers=fh).status_code == 200
    r = http.post(f"{BASE}/{vaga}/escolher-freelancer", json={"barbeiro_id": fid}, headers=loja["headers"])
    assert r.status_code == 200, r.text
    return vaga


def _confirmar(http, vaga, fh):
    return http.post(f"{BASE}/{vaga}/confirmar-diaria", headers=fh)


def _status(http, fid, fh, status, barbearia_id=None):
    corpo = {"status": status}
    if barbearia_id:
        corpo["barbearia_id"] = barbearia_id
    return http.post(f"/api/v1/freelancer/{fid}/alterar-status", json=corpo, headers=fh)


def _pendentes(http, h):
    r = http.get(f"{AVAL}/pendentes-diaria", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _avaliar_barbearia(http, loja, vaga, fh, nota=5):
    return http.post(f"{AVAL}/barbearia/{loja['id']}", json={"vaga_id": vaga, "nota": nota}, headers=fh)


def _avaliar_freelancer(http, loja, vaga, fid, nota=4):
    return http.post(f"{AVAL}/freelancer/{fid}", json={"vaga_id": vaga, "nota": nota}, headers=loja["headers"])


def test_confirmacao_deixa_presente_na_barbearia_da_vaga(http):
    loja = _barbearia("dono@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    fid, fh = _freelancer("marcos@t.com")  # online na região
    vaga = _ate_selecao(http, loja, (fid, fh))
    assert _u(fid).presente_em_local is not True  # seleção sozinha não muda nada

    assert _confirmar(http, vaga, fh).status_code == 200
    u = _u(fid)
    assert u.presente_em_local is True and u.barbearia_atual_id == loja["id"]
    assert u.online_regiao is False and u.horario_chegada is not None
    perfil = http.get("/api/v1/usuarios/perfil-completo", headers=fh).json()
    assert perfil["presente_em_local"] is True and perfil["barbearia_atual_nome"] == f"Barbearia dono@t.com"
    c = _conexao(vaga)
    assert c.status == "CONFIRMADA" and c.presenca_em is not None and c.saida_em is None
    # Cadeira livre: já fica com ele (vaga ocupada).
    v = _db(lambda db: db.get(models.CadeiraAcionada, vaga))
    assert v.status == "ocupada_por_barbeiro"
    assert _db(lambda db: db.get(models.Cadeira, v.cadeira_id)).freelancer_id == fid


def test_offline_tambem_fica_presente_e_cadeira_bloqueada_espera_desbloqueio(http):
    loja = _barbearia("dono@t.com", 1)  # cadeira BLOQUEADA
    fid, fh = _freelancer("off@t.com")
    vaga = _ate_selecao(http, loja, (fid, fh))
    db = SessionLocal()
    db.query(models.Usuario).filter(models.Usuario.id == fid).update(
        {"online_regiao": False, "disponivel": False})
    db.commit()
    db.close()

    assert _confirmar(http, vaga, fh).status_code == 200
    u = _u(fid)
    assert u.presente_em_local is True and u.barbearia_atual_id == loja["id"]
    assert _db(lambda db: db.get(models.CadeiraAcionada, vaga)).status == "aguardando_desbloqueio"


def test_duas_avaliacoes_liberadas_na_confirmacao(http):
    loja = _barbearia("dono@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    fid, fh = _freelancer("marcos@t.com")
    vaga = _ate_selecao(http, loja, (fid, fh))
    # Antes da confirmação: nada liberado, e avaliar pela diária é recusado.
    assert _pendentes(http, fh) == [] and _pendentes(http, loja["headers"]) == []
    assert _avaliar_barbearia(http, loja, vaga, fh).status_code == 400
    assert _avaliar_freelancer(http, loja, vaga, fid).status_code == 400

    _confirmar(http, vaga, fh)
    pf = _pendentes(http, fh)
    pd = _pendentes(http, loja["headers"])
    assert [(p["vaga_id"], p["alvo"], p["barbearia_id"]) for p in pf] == [(vaga, "barbearia", loja["id"])]
    assert [(p["vaga_id"], p["alvo"], p["freelancer_id"]) for p in pd] == [(vaga, "freelancer", fid)]

    # Sem sair da barbearia e sem nenhum atendimento de cliente.
    r = _avaliar_barbearia(http, loja, vaga, fh)
    assert r.status_code == 200, r.text
    r = _avaliar_freelancer(http, loja, vaga, fid)
    assert r.status_code == 200, r.text
    assert _pendentes(http, fh) == [] and _pendentes(http, loja["headers"]) == []

    # Duplicada não passa; as gravadas ficam vinculadas à diária.
    assert _avaliar_barbearia(http, loja, vaga, fh).status_code == 400
    assert _avaliar_freelancer(http, loja, vaga, fid).status_code == 400
    assert _db(lambda db: db.query(models.AvaliacaoBarbearia).filter(models.AvaliacaoBarbearia.vaga_id == vaga).count()) == 1
    af = _db(lambda db: db.query(models.AvaliacaoFreelancer).filter(models.AvaliacaoFreelancer.vaga_id == vaga).all())
    assert len(af) == 1 and af[0].tipo_avaliador == "barbearia"
    # Histórico no perfil: aparece entre as avaliações recebidas.
    rec = http.get(f"{AVAL}/barbearia/{loja['id']}/recebidas", headers=loja["headers"]).json()
    assert any(a.get("nota") == 5 for a in rec)


def test_saida_encerra_presenca_e_mantem_avaliacoes(http):
    loja = _barbearia("dono@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    fid, fh = _freelancer("marcos@t.com")
    vaga = _ate_selecao(http, loja, (fid, fh))
    _confirmar(http, vaga, fh)
    _avaliar_freelancer(http, loja, vaga, fid)  # dono já avaliou; freelancer ainda não

    r = _status(http, fid, fh, "online")
    assert r.status_code == 200, r.text
    u = _u(fid)
    assert u.presente_em_local is False and u.barbearia_atual_id is None and u.online_regiao is True
    c = _conexao(vaga)
    assert c.saida_em is not None and c.status == "CONFIRMADA"  # histórico preservado
    # A avaliação do freelancer continua disponível; a do dono continua registrada.
    assert [p["vaga_id"] for p in _pendentes(http, fh)] == [vaga]
    assert _avaliar_barbearia(http, loja, vaga, fh).status_code == 200
    assert _db(lambda db: db.query(models.AvaliacaoFreelancer).filter(models.AvaliacaoFreelancer.vaga_id == vaga).count()) == 1


def test_saida_para_offline_tambem_grava_saida(http):
    loja = _barbearia("dono@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    fid, fh = _freelancer("marcos@t.com")
    vaga = _ate_selecao(http, loja, (fid, fh))
    _confirmar(http, vaga, fh)
    assert _status(http, fid, fh, "offline").status_code == 200
    assert _u(fid).presente_em_local is False
    assert _conexao(vaga).saida_em is not None


def test_so_os_envolvidos_avaliam(http):
    loja = _barbearia("dono@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    outra = _barbearia("outro@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    fid, fh = _freelancer("marcos@t.com")
    intruso, ih = _freelancer("intruso@t.com")
    vaga = _ate_selecao(http, loja, (fid, fh))
    _confirmar(http, vaga, fh)

    # Outro freelancer, outro dono, ou barbearia/freelancer trocados: recusados.
    assert _avaliar_barbearia(http, loja, vaga, ih).status_code == 403
    assert http.post(f"{AVAL}/freelancer/{fid}", json={"vaga_id": vaga, "nota": 1},
                     headers=outra["headers"]).status_code == 403
    assert _avaliar_barbearia(http, outra, vaga, fh).status_code == 400
    assert _avaliar_freelancer(http, loja, vaga, intruso).status_code == 400
    assert _pendentes(http, ih) == [] and _pendentes(http, outra["headers"]) == []


def test_selecao_cancelada_antes_da_confirmacao_nao_libera(http):
    loja = _barbearia("dono@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    fid, fh = _freelancer("marcos@t.com")
    vaga = _ate_selecao(http, loja, (fid, fh))
    r = http.post(f"{BASE}/{vaga}/cancelar", json={"motivo": "imprevisto"}, headers=loja["headers"])
    assert r.status_code == 200, r.text
    assert _u(fid).presente_em_local is not True
    assert _pendentes(http, fh) == [] and _pendentes(http, loja["headers"]) == []
    assert _avaliar_barbearia(http, loja, vaga, fh).status_code == 400
    assert _conexao(vaga) is None


def test_nunca_presente_em_duas_barbearias(http):
    a = _barbearia("a@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    b = _barbearia("b@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    fid, fh = _freelancer("marcos@t.com")
    assert _status(http, fid, fh, "presente", a["id"]).status_code == 200
    vaga = _ate_selecao(http, b, (fid, fh))

    assert _confirmar(http, vaga, fh).status_code == 200
    u = _u(fid)
    assert u.presente_em_local is True and u.barbearia_atual_id == b["id"]
    presentes = _db(lambda db: db.query(models.Usuario).filter(
        models.Usuario.id == fid, models.Usuario.presente_em_local == True).count())  # noqa: E712
    assert presentes == 1
    # Cadeira da barbearia A não ficou presa com ele.
    assert _db(lambda db: db.query(models.Cadeira).filter(
        models.Cadeira.barbearia_id == a["id"], models.Cadeira.freelancer_id == fid).count()) == 0


def test_atendimento_em_aberto_em_outra_barbearia_bloqueia_confirmacao(http):
    a = _barbearia("a@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    b = _barbearia("b@t.com", 1, status=models.StatusCadeira.DISPONIVEL)
    fid, fh = _freelancer("marcos@t.com")
    _status(http, fid, fh, "presente", a["id"])
    db = SessionLocal()
    cliente = models.Usuario(nome="cli", email="cli@t.com", senha_hash="x", tipo="cliente", perfil_aprovado=True)
    db.add(cliente)
    db.flush()
    db.add(models.Chamado(cliente_id=cliente.id, barbeiro_id=fid, barbearia_id=a["id"], status="em_atendimento",
                          data_hora_inicio=datetime.utcnow()))
    db.commit()
    db.close()
    vaga = _ate_selecao(http, b, (fid, fh))

    r = _confirmar(http, vaga, fh)
    assert r.status_code == 409 and "atendimento" in r.json()["detail"]
    u = _u(fid)
    assert u.barbearia_atual_id == a["id"]  # nada mudou
    assert _db(lambda db: db.get(models.CadeiraAcionada, vaga)).status == "aguardando_confirmacao"


def test_clique_repetido_nao_duplica_presenca_nem_conexao(http):
    loja = _barbearia("dono@t.com", 1)
    fid, fh = _freelancer("marcos@t.com")
    vaga = _ate_selecao(http, loja, (fid, fh))
    assert _confirmar(http, vaga, fh).status_code == 200
    assert _confirmar(http, vaga, fh).status_code == 200
    assert _db(lambda db: db.query(models.ConexaoDiaria).filter(models.ConexaoDiaria.vaga_id == vaga).count()) == 1
    assert len(_pendentes(http, fh)) == 1

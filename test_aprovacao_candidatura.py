"""
Correção urgente (27/11/2026): só freelancer APROVADO pelo ADM se candidata ou confirma diária.

Pendente / em análise, reprovado (perfil_aprovado volta a False) ou bloqueado pelo ADM: o
servidor recusa, mesmo chamando a API direto. O status é lido do banco a cada pedido.

    .venv/Scripts/python -m pytest test_aprovacao_candidatura.py -v
"""

from test_anuncio_vagas import BASE, _barbearia, _freelancer, _publicar, _usuario, http  # noqa: F401
from app import models
from app.database import SessionLocal

MENSAGEM = "Seu perfil ainda está em análise. Você poderá se candidatar às vagas assim que for aprovado pelo BarberMove."


def _definir(uid, **campos):
    db = SessionLocal()
    try:
        db.query(models.Usuario).filter(models.Usuario.id == uid).update(campos)
        db.commit()
    finally:
        db.close()


def _usuario_db(uid):
    db = SessionLocal()
    try:
        return db.query(models.Usuario).filter(models.Usuario.id == uid).first()
    finally:
        db.close()


def _contar_candidaturas(fid):
    db = SessionLocal()
    try:
        return db.query(models.CadeiraAcionadaCandidatura).filter(
            models.CadeiraAcionadaCandidatura.barbeiro_id == fid).count()
    finally:
        db.close()


def _candidatar(http, vaga_id, fh):
    return http.post(f"{BASE}/{vaga_id}/candidatar-se", headers=fh)


def test_freelancer_pendente_nao_se_candidata(http):
    loja = _barbearia("dono@t.com", 1)
    vaga = _publicar(http, loja, 1)[0]
    fid, fh = _freelancer("pendente@t.com")
    _definir(fid, perfil_aprovado=False)  # em análise

    r = _candidatar(http, vaga, fh)
    assert r.status_code == 403 and r.json()["detail"] == MENSAGEM
    assert _contar_candidaturas(fid) == 0
    # Pix da taxa também não sai (mesma validação da candidatura).
    r = http.post("/api/v1/cobrancas/pix/candidatura-vaga", json={"vaga_id": vaga}, headers=fh)
    assert r.status_code in (403, 503)
    if r.status_code == 403:
        assert r.json()["detail"] == MENSAGEM


def test_freelancer_reprovado_ou_bloqueado_nao_se_candidata(http):
    loja = _barbearia("dono@t.com", 1)
    vaga = _publicar(http, loja, 1)[0]
    reprovado, rh = _freelancer("reprovado@t.com")
    _definir(reprovado, perfil_aprovado=False)  # ADM tirou a aprovação
    bloqueado, bh = _freelancer("bloqueado@t.com")
    _definir(bloqueado, bloqueado_por_admin=True)

    for fid, fh in ((reprovado, rh), (bloqueado, bh)):
        r = _candidatar(http, vaga, fh)
        assert r.status_code == 403 and r.json()["detail"] == MENSAGEM
        assert _contar_candidaturas(fid) == 0


def test_freelancer_aprovado_se_candidata_normalmente(http):
    loja = _barbearia("dono@t.com", 1)
    vaga = _publicar(http, loja, 1)[0]
    fid, fh = _freelancer("aprovado@t.com")
    assert _candidatar(http, vaga, fh).status_code == 200
    assert _contar_candidaturas(fid) == 1


def test_aprovacao_do_adm_libera_na_hora_sem_novo_cadastro(http):
    loja = _barbearia("dono@t.com", 1)
    vaga = _publicar(http, loja, 1)[0]
    fid, fh = _freelancer("novo@t.com")
    _definir(fid, perfil_aprovado=False)
    assert _candidatar(http, vaga, fh).status_code == 403

    _, admin_h = _usuario("admin", "adm@t.com")
    assert http.post(f"/admin/api/aprovar/{fid}", headers=admin_h).status_code == 200
    # Mesmo token, sem novo cadastro nem novo envio de fotos.
    assert _candidatar(http, vaga, fh).status_code == 200


def test_freelancer_nao_aprova_a_si_mesmo(http):
    fid, fh = _freelancer("esperto@t.com")
    _definir(fid, perfil_aprovado=False)
    http.patch("/api/v1/usuarios/me", json={"perfil_aprovado": True, "nome": "Esperto"}, headers=fh)
    assert _usuario_db(fid).perfil_aprovado is False
    assert http.post(f"/admin/api/aprovar/{fid}", headers=fh).status_code in (401, 403)
    assert _usuario_db(fid).perfil_aprovado is False


def test_candidatura_antiga_de_nao_aprovado_nao_e_escolhida_nem_confirmada(http):
    """Candidatura feita antes da correção: some da lista do dono e não confirma diária."""
    loja = _barbearia("dono@t.com", 1)
    vaga = _publicar(http, loja, 1)[0]
    fid, fh = _freelancer("antigo@t.com")
    assert _candidatar(http, vaga, fh).status_code == 200
    _definir(fid, perfil_aprovado=False)

    assert http.get(f"{BASE}/{vaga}/candidatos", headers=loja["headers"]).json() == []
    r = http.post(f"{BASE}/{vaga}/escolher-freelancer", json={"barbeiro_id": fid}, headers=loja["headers"])
    assert r.status_code == 409


def test_selecionado_que_perdeu_aprovacao_nao_confirma(http):
    loja = _barbearia("dono@t.com", 1)
    vaga = _publicar(http, loja, 1)[0]
    fid, fh = _freelancer("sel@t.com")
    assert _candidatar(http, vaga, fh).status_code == 200
    r = http.post(f"{BASE}/{vaga}/escolher-freelancer", json={"barbeiro_id": fid}, headers=loja["headers"])
    assert r.status_code == 200, r.text
    _definir(fid, perfil_aprovado=False)

    r = http.post(f"{BASE}/{vaga}/confirmar-diaria", headers=fh)
    assert r.status_code == 403 and r.json()["detail"] == MENSAGEM

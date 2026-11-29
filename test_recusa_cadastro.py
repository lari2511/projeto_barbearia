"""
Correção urgente (29/11/2026): recusar cadastro no /admin não apaga mais o usuário.

Antes a recusa era uma exclusão e parava em 409 "já tem histórico no app (refresh_tokens)".
Agora: status RECUSADO + data/hora + 1 notificação; nada do usuário é apagado; o freelancer
pode pedir nova análise (volta a EM ANÁLISE, a recusa fica no histórico).

    .venv/Scripts/python -m pytest test_recusa_cadastro.py -v
"""
from datetime import datetime, timedelta

from test_anuncio_vagas import BASE, _barbearia, _freelancer, _publicar, _usuario, http  # noqa: F401
from app import analise_cadastro, models
from app.database import SessionLocal


def _definir(uid, **campos):
    db = SessionLocal()
    try:
        db.query(models.Usuario).filter(models.Usuario.id == uid).update(campos)
        db.commit()
    finally:
        db.close()


def _consultar(fn):
    db = SessionLocal()
    try:
        return fn(db)
    finally:
        db.close()


def _pendente(email):
    fid, fh = _freelancer(email)
    _definir(fid, perfil_aprovado=False)
    return fid, fh


def _com_historico(fid):
    """refresh_tokens (o bloqueio relatado), conversa de suporte e candidatura."""
    db = SessionLocal()
    try:
        db.add(models.RefreshToken(usuario_id=fid, token_hash=f"h{fid}".ljust(64, "0"), familia="f" * 36,
                                   expira_em=datetime.utcnow() + timedelta(days=30)))
        chamado = models.ChamadoSuporte(usuario_id=fid, tipo_perfil="barbeiro")
        db.add(chamado)
        db.flush()
        db.add(models.MensagemSuporte(chamado_suporte_id=chamado.id, remetente_id=fid, remetente_tipo="barbeiro", mensagem="Oi"))
        db.commit()
    finally:
        db.close()


def _notificacoes(fid):
    return _consultar(lambda db: db.query(models.Notificacao).filter(
        models.Notificacao.usuario_id == fid, models.Notificacao.tipo == "perfil_recusado").all())


def test_recusa_com_refresh_tokens_vira_recusado_sem_apagar_nada(http):
    _, adm = _usuario("admin", "adm@t.com")
    fid, fh = _pendente("frl@t.com")
    _com_historico(fid)

    r = http.post(f"/admin/api/rejeitar/{fid}", headers=adm)
    assert r.status_code == 200, r.text
    assert r.json()["status_analise"] == "RECUSADO" and r.json()["recusado_em"]

    u = _consultar(lambda db: db.query(models.Usuario).filter(models.Usuario.id == fid).first())
    assert u is not None and u.perfil_aprovado is False and u.perfil_recusado_em is not None
    # Nada foi apagado.
    assert _consultar(lambda db: db.query(models.RefreshToken).filter(models.RefreshToken.usuario_id == fid).count()) == 1
    assert _consultar(lambda db: db.query(models.ChamadoSuporte).filter(models.ChamadoSuporte.usuario_id == fid).count()) == 1
    assert _consultar(lambda db: db.query(models.MensagemSuporte).count()) == 1
    assert _consultar(lambda db: db.query(models.RadarFreelancer).filter(models.RadarFreelancer.freelancer_id == fid).count()) == 1

    # Ficha do ADM mostra RECUSADO com data/hora e o evento no histórico.
    ficha = http.get(f"/admin/api/usuario/{fid}", headers=adm).json()
    assert ficha["status_analise"] == "RECUSADO" and ficha["recusado_em"]
    assert [h["evento"] for h in ficha["historico_analise"]] == ["RECUSADO"]
    # Sai da fila de pendentes e entra na lista de recusados.
    assert all(i["id"] != fid for i in http.get("/admin/api/lista?tipo=barbeiro&situacao=pendente", headers=adm).json())
    assert all(i["id"] != fid for i in http.get("/admin/api/pendentes", headers=adm).json())
    recusados = http.get("/admin/api/lista?tipo=barbeiro&situacao=recusado", headers=adm).json()
    assert [i["id"] for i in recusados] == [fid] and recusados[0]["recusado"] is True


def test_freelancer_recebe_uma_notificacao_so_dele(http):
    _, adm = _usuario("admin", "adm@t.com")
    fid, fh = _pendente("frl@t.com")
    outro, oh = _pendente("outro@t.com")

    assert http.post(f"/admin/api/rejeitar/{fid}", headers=adm).status_code == 200
    # Clique duplo / segunda aba: não duplica a notificação nem muda a data.
    data1 = _consultar(lambda db: db.get(models.Usuario, fid).perfil_recusado_em)
    r = http.post(f"/admin/api/rejeitar/{fid}", headers=adm)
    assert r.status_code == 200 and r.json()["ja_estava_recusado"] is True
    assert _consultar(lambda db: db.get(models.Usuario, fid).perfil_recusado_em) == data1

    notifs = _notificacoes(fid)
    assert len(notifs) == 1
    assert notifs[0].mensagem == analise_cadastro.MENSAGEM_RECUSA_FREELANCER
    assert "Equipe BarberMove." in notifs[0].mensagem
    # Aparece no app do próprio freelancer; o outro não recebe nada.
    lista = http.get("/api/v1/notificacoes/?limite=20", headers=fh).json()
    assert any(n["tipo"] == "perfil_recusado" for n in lista)
    assert _notificacoes(outro) == []
    assert not any(n["tipo"] == "perfil_recusado" for n in http.get("/api/v1/notificacoes/?limite=20", headers=oh).json())
    # Histórico registra uma recusa só.
    assert [h["evento"] for h in analise_cadastro.historico(SessionLocal(), fid)] == ["RECUSADO"]


def test_recusado_nao_ve_nem_se_candidata_a_vagas(http):
    _, adm = _usuario("admin", "adm@t.com")
    loja = _barbearia("dono@t.com", 1)
    vaga = _publicar(http, loja, 1)[0]
    fid, fh = _pendente("frl@t.com")
    assert http.get(f"{BASE}/ativas", headers=fh).json()  # em análise ainda vê (regra de 27/11)

    http.post(f"/admin/api/rejeitar/{fid}", headers=adm)
    assert http.get(f"{BASE}/ativas", headers=fh).json() == []
    r = http.post(f"{BASE}/{vaga}/candidatar-se", headers=fh)
    assert r.status_code == 403 and r.json()["detail"] == analise_cadastro.MENSAGEM_PERFIL_RECUSADO
    assert _consultar(lambda db: db.query(models.CadeiraAcionadaCandidatura).filter(
        models.CadeiraAcionadaCandidatura.barbeiro_id == fid).count()) == 0

    perfil = http.get("/api/v1/usuarios/perfil-completo", headers=fh).json()
    assert perfil["status_analise"] == "RECUSADO" and perfil["perfil_aprovado"] is False


def test_historico_de_candidatura_preservado_na_recusa(http):
    """Freelancer que já tinha candidatura (ex.: perdeu aprovação): a recusa não apaga nada."""
    _, adm = _usuario("admin", "adm@t.com")
    loja = _barbearia("dono@t.com", 1)
    vaga = _publicar(http, loja, 1)[0]
    fid, fh = _freelancer("frl@t.com")
    assert http.post(f"{BASE}/{vaga}/candidatar-se", headers=fh).status_code == 200
    _definir(fid, perfil_aprovado=False)
    _com_historico(fid)

    assert http.post(f"/admin/api/rejeitar/{fid}", headers=adm).status_code == 200
    assert _consultar(lambda db: db.query(models.CadeiraAcionadaCandidatura).filter(
        models.CadeiraAcionadaCandidatura.barbeiro_id == fid).count()) == 1
    assert _consultar(lambda db: db.query(models.RefreshToken).filter(models.RefreshToken.usuario_id == fid).count()) == 1


def test_adm_continua_aprovando_outros_normalmente(http):
    _, adm = _usuario("admin", "adm@t.com")
    loja = _barbearia("dono@t.com", 1)
    vaga = _publicar(http, loja, 1)[0]
    recusado, _ = _pendente("recusado@t.com")
    aprovado, ah = _pendente("aprovado@t.com")

    assert http.post(f"/admin/api/rejeitar/{recusado}", headers=adm).status_code == 200
    r = http.post(f"/admin/api/aprovar/{aprovado}", headers=adm)
    assert r.status_code == 200 and r.json()["status"] == "aprovado"
    assert http.post(f"{BASE}/{vaga}/candidatar-se", headers=ah).status_code == 200
    # Aprovado não pode ser recusado por engano.
    assert http.post(f"/admin/api/rejeitar/{aprovado}", headers=adm).status_code == 400
    assert _notificacoes(aprovado) == []


def test_nova_analise_apos_recusa(http):
    _, adm = _usuario("admin", "adm@t.com")
    loja = _barbearia("dono@t.com", 1)
    vaga = _publicar(http, loja, 1)[0]
    fid, fh = _pendente("frl@t.com")
    http.post(f"/admin/api/rejeitar/{fid}", headers=adm)

    r = http.post("/api/v1/usuarios/me/solicitar-nova-analise", headers=fh)
    assert r.status_code == 200 and r.json()["status_analise"] == "EM_ANALISE"
    # Pedir de novo não muda nada.
    assert http.post("/api/v1/usuarios/me/solicitar-nova-analise", headers=fh).json()["status_analise"] == "EM_ANALISE"

    u = _consultar(lambda db: db.get(models.Usuario, fid))
    assert u.perfil_aprovado is False and u.perfil_recusado_em is None
    # Volta para a fila do ADM, com a recusa anterior preservada no histórico.
    assert fid in [i["id"] for i in http.get("/admin/api/lista?tipo=barbeiro&situacao=pendente", headers=adm).json()]
    ficha = http.get(f"/admin/api/usuario/{fid}", headers=adm).json()
    assert ficha["status_analise"] == "EM_ANALISE"
    assert [h["evento"] for h in ficha["historico_analise"]] == ["RECUSADO", "NOVA_ANALISE"]
    # Ainda não se candidata (em análise).
    assert http.post(f"{BASE}/{vaga}/candidatar-se", headers=fh).status_code == 403

    # Nova aprovação libera.
    assert http.post(f"/admin/api/aprovar/{fid}", headers=adm).status_code == 200
    assert http.post(f"{BASE}/{vaga}/candidatar-se", headers=fh).status_code == 200
    eventos = [h["evento"] for h in http.get(f"/admin/api/usuario/{fid}", headers=adm).json()["historico_analise"]]
    assert eventos == ["RECUSADO", "NOVA_ANALISE", "APROVADO"]


def test_nova_recusa_depois_de_nova_analise_notifica_de_novo(http):
    _, adm = _usuario("admin", "adm@t.com")
    fid, fh = _pendente("frl@t.com")
    http.post(f"/admin/api/rejeitar/{fid}", headers=adm)
    http.post("/api/v1/usuarios/me/solicitar-nova-analise", headers=fh)
    assert http.post(f"/admin/api/rejeitar/{fid}", headers=adm).json()["ja_estava_recusado"] is False
    assert len(_notificacoes(fid)) == 2


def test_so_recusado_pede_nova_analise(http):
    fid, fh = _freelancer("aprovado@t.com")
    assert http.post("/api/v1/usuarios/me/solicitar-nova-analise", headers=fh).status_code == 400
    _definir(fid, perfil_aprovado=False)
    r = http.post("/api/v1/usuarios/me/solicitar-nova-analise", headers=fh)
    assert r.status_code == 200 and r.json()["status_analise"] == "EM_ANALISE"
    assert analise_cadastro.historico(SessionLocal(), fid) == []

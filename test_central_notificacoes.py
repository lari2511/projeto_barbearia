"""
Central de Notificações do ADM (/admin/api/central-notificacoes): cada público recebe só o
que foi enviado a ele, no sino (tabela notificacoes), em tempo real (WebSocket) e por push
quando houver. Sem duplicar, com histórico, só ADM.

    .venv/Scripts/python -m pytest test_central_notificacoes.py -v
"""

import json
import os
import tempfile
import uuid
from datetime import datetime

_DB = os.path.join(tempfile.mkdtemp(prefix="bm_central_notif_"), "teste.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_DB}"
os.environ["RATE_LIMIT_DESATIVADO"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import firebase_config, models  # noqa: E402
from app.database import Base, SessionLocal, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.routes import create_access_token  # noqa: E402

BASE = "/admin/api/central-notificacoes"
SINO = "/api/v1/notificacoes/"


@pytest.fixture()
def http():
    Base.metadata.drop_all(bind=engine)
    init_db()
    yield TestClient(app)


def _criar(tipo, email, **extras):
    db = SessionLocal()
    try:
        u = models.Usuario(nome=email.split("@")[0], email=email, senha_hash="x", tipo=tipo, perfil_aprovado=True, **extras)
        db.add(u)
        db.commit()
        db.refresh(u)
        return u.id, {"Authorization": f"Bearer {create_access_token({'sub': str(u.id), 'tipo': tipo})}"}
    finally:
        db.close()


@pytest.fixture()
def base(http):
    """2 de cada perfil + 1 excluído e 1 bloqueado (não recebem) + o ADM."""
    pessoas = {
        "freelancers": [_criar("barbeiro", "f1@t.com"), _criar("barbeiro", "f2@t.com")],
        "proprietarios": [_criar("barbearia", "p1@t.com"), _criar("barbearia", "p2@t.com")],
        "clientes": [_criar("cliente", "c1@t.com"), _criar("cliente", "c2@t.com")],
    }
    _criar("barbeiro", "excluido@t.com", excluido_em=datetime.utcnow())
    _criar("cliente", "bloqueado@t.com", bloqueado_por_admin=True)
    adm = _criar("admin", "adm@t.com")[1]
    return http, adm, pessoas


def _enviar(http, adm, publico, titulo="Aviso importante", mensagem="Mensagem do ADM", chave=None):
    return http.post(f"{BASE}/enviar", headers=adm, json={
        "publico": publico, "titulo": titulo, "mensagem": mensagem, "chave": chave or str(uuid.uuid4()),
    })


def _sino(http, headers):
    r = http.get(SINO, headers=headers)
    assert r.status_code == 200, r.text
    return [n for n in r.json() if n["tipo"] == "aviso_adm"]


@pytest.mark.parametrize("publico", ["freelancers", "proprietarios", "clientes"])
def test_cada_publico_recebe_so_o_seu(base, publico):
    http, adm, pessoas = base
    titulo = f"Só para {publico}"

    contagem = http.get(f"{BASE}/destinatarios", params={"publico": publico}, headers=adm).json()
    assert contagem["total"] == 2

    r = _enviar(http, adm, publico, titulo=titulo, mensagem=f"Olá, {publico}!")
    assert r.status_code == 200, r.text
    envio = r.json()["envio"]
    assert envio["total_destinatarios"] == 2  # o sino já foi gravado; tempo real/push vêm logo depois

    for grupo, membros in pessoas.items():
        for _, headers in membros:
            avisos = _sino(http, headers)
            if grupo == publico:
                assert [(a["titulo"], a["mensagem"]) for a in avisos] == [(titulo, f"Olá, {publico}!")]
                assert avisos[0]["lido"] is False
            else:
                assert avisos == []

    db = SessionLocal()
    try:
        destinos = {n.usuario_id for n in db.query(models.Notificacao).filter_by(tipo="aviso_adm")}
        assert destinos == {uid for uid, _ in pessoas[publico]}  # excluído/bloqueado/ADM ficam de fora
    finally:
        db.close()

    (h,) = http.get(f"{BASE}/historico", headers=adm).json()["itens"]
    assert h["publico"] == publico and h["titulo"] == titulo and h["total_destinatarios"] == 2
    assert h["criado_em"] and h["admin_nome"] == "adm"
    assert h["status"] == "CONCLUIDO" and h["concluido_em"]


def test_tempo_real_chega_so_ao_publico_conectado(base):
    http, adm, pessoas = base
    (fid, fh), _ = pessoas["freelancers"]
    (cid, ch), _ = pessoas["clientes"]
    token_f = fh["Authorization"].split()[1]
    token_c = ch["Authorization"].split()[1]
    with http.websocket_connect("/ws/notificacoes") as ws_f, http.websocket_connect("/ws/notificacoes") as ws_c:
        ws_f.send_text(json.dumps({"tipo": "auth", "token": token_f}))
        ws_c.send_text(json.dumps({"tipo": "auth", "token": token_c}))
        for ws in (ws_f, ws_c):  # garante que o auth foi processado
            ws.send_text("ping")
            assert ws.receive_text() == "pong"

        envio = _enviar(http, adm, "freelancers", titulo="Ao vivo", mensagem="Chegou na hora").json()["envio"]
        recebido = json.loads(ws_f.receive_text())
        assert recebido == {"type": "aviso_adm", "mensagem_id": envio["id"], "titulo": "Ao vivo", "mensagem": "Chegou na hora"}
        ws_c.send_text("ping")
        assert ws_c.receive_text() == "pong"  # o cliente não recebeu nada antes do pong

    (h,) = http.get(f"{BASE}/historico", headers=adm).json()["itens"]
    assert h["tempo_real"] == 1


def test_sem_firebase_registra_situacao_sem_interromper(base):
    http, adm, pessoas = base
    assert not firebase_config.FIREBASE_DISPONIVEL
    _enviar(http, adm, "clientes")
    (h,) = http.get(f"{BASE}/historico", headers=adm).json()["itens"]
    assert h["sem_push"] == 2 and h["push_enviados"] == 0 and "desligado" in h["push_situacao"]
    for _, headers in pessoas["clientes"]:
        assert len(_sino(http, headers)) == 1


def test_push_falha_de_um_nao_impede_os_outros(base, monkeypatch):
    http, adm, pessoas = base
    db = SessionLocal()
    try:
        for (uid, _), token in zip(pessoas["proprietarios"], ["tok-bom", "tok-ruim"]):
            db.get(models.Usuario, uid).device_token = token
        db.commit()
    finally:
        db.close()
    _criar("barbearia", "p3@t.com")  # sem aparelho
    enviados = []

    def push_falso(token, titulo, mensagem, data=None):
        enviados.append(token)
        if token == "tok-ruim":
            raise RuntimeError("token inválido")  # simulando falha bruta do FCM
        return True

    monkeypatch.setattr(firebase_config, "FIREBASE_DISPONIVEL", True)
    monkeypatch.setattr(firebase_config, "enviar_push_aviso", push_falso)
    assert http.get(f"{BASE}/destinatarios", params={"publico": "proprietarios"}, headers=adm).json()["com_aparelho_push"] == 2

    _enviar(http, adm, "proprietarios")
    (h,) = http.get(f"{BASE}/historico", headers=adm).json()["itens"]
    assert sorted(enviados) == ["tok-bom", "tok-ruim"]
    assert (h["total_destinatarios"], h["push_enviados"], h["push_falhas"], h["sem_push"]) == (3, 1, 1, 1)


def test_sem_duplicidade(base):
    http, adm, pessoas = base
    chave = str(uuid.uuid4())
    r1 = _enviar(http, adm, "freelancers", chave=chave)
    r2 = _enviar(http, adm, "freelancers", chave=chave)  # duplo clique / reenvio da tela
    assert r1.status_code == r2.status_code == 200
    assert r2.json()["ja_enviado"] is True and r2.json()["envio"]["id"] == r1.json()["envio"]["id"]

    r3 = _enviar(http, adm, "freelancers")  # mesmo texto, novo formulário, logo em seguida
    assert r3.status_code == 409

    assert _enviar(http, adm, "clientes").status_code == 200  # mesmo texto para outro público pode
    assert _enviar(http, adm, "freelancers", mensagem="Outra mensagem").status_code == 200

    for _, headers in pessoas["freelancers"]:
        assert len(_sino(http, headers)) == 2
    assert len(http.get(f"{BASE}/historico", headers=adm).json()["itens"]) == 3


def test_validacoes(base):
    http, adm, _ = base
    assert _enviar(http, adm, "admins").status_code == 400
    assert _enviar(http, adm, "clientes", titulo="  ").status_code == 400
    assert _enviar(http, adm, "clientes", mensagem="").status_code == 400
    assert _enviar(http, adm, "clientes", titulo="x" * 81).status_code == 400
    assert _enviar(http, adm, "clientes", chave="curta").status_code == 400
    assert http.get(f"{BASE}/historico", headers=adm).json()["itens"] == []


def test_somente_admin(base):
    http, _, pessoas = base
    assert _enviar(http, {}, "clientes").status_code == 401
    for grupo in pessoas.values():
        _, headers = grupo[0]
        assert _enviar(http, headers, "clientes").status_code == 403
        assert http.get(f"{BASE}/historico", headers=headers).status_code == 403
        assert http.get(f"{BASE}/destinatarios", params={"publico": "clientes"}, headers=headers).status_code == 403


def test_tela_no_painel(http):
    html = http.get("/admin/").text
    assert "CENTRAL DE NOTIFICAÇÕES" in html and "ENVIAR NOTIFICAÇÃO" in html

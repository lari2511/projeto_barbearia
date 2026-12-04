"""
Estatísticas de downloads (painel ADM): eventos do site /baixar, download iniciado em /apk/latest
e 1ª abertura do app. Sem duplicar recarga/clique repetido, sem contar atualização do app,
só ADM vê.

    .venv/Scripts/python -m pytest test_estatisticas_download.py -v
"""

import os
import tempfile
from datetime import date, datetime, timedelta

_DB = os.path.join(tempfile.mkdtemp(prefix="bm_estat_dl_"), "teste.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_DB}"
_APKS = tempfile.mkdtemp(prefix="bm_estat_apk_")
os.environ["APK_DOWNLOAD_DIR"] = _APKS
os.environ["RATE_LIMIT_DESATIVADO"] = "1"
with open(os.path.join(_APKS, "BarberMove.apk"), "wb") as f:
    f.write(b"PK-apk-falso")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import models  # noqa: E402
from app.database import Base, SessionLocal, engine, init_db  # noqa: E402
from app.estatisticas_download import classificar_origem  # noqa: E402
from app.main import app  # noqa: E402
from app.pagamento_diario import agora_sp  # noqa: E402
from test_anuncio_vagas import _usuario  # noqa: E402

EVENTO = "/api/v1/estatisticas-download/evento"
RESUMO = "/admin/api/downloads/resumo"
ANDROID = {"User-Agent": "Mozilla/5.0 (Linux; Android 13; SM-A135M) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"}
IPHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1"}


@pytest.fixture()
def http():
    Base.metadata.drop_all(bind=engine)
    init_db()
    yield TestClient(app)


_n_admin = [0]


def _admin():
    _n_admin[0] += 1
    return _usuario("admin", f"adm{_n_admin[0]}@t.com")[1]


def _resumo(http, **params):
    r = http.get(RESUMO, params=params or {"periodo": "hoje"}, headers=_admin())
    assert r.status_code == 200, r.text
    return r.json()


def _evento(http, tipo, visitante="aaaaaaaa-1111", headers=ANDROID, **extra):
    return http.post(EVENTO, json={"tipo": tipo, "visitante": visitante, **extra}, headers=headers)


def _contar():
    db = SessionLocal()
    try:
        return db.query(models.EventoDownload).count()
    finally:
        db.close()


def test_indicadores_separados_e_sem_duplicidade(http):
    for _ in range(3):  # recarregou a página 3 vezes
        assert _evento(http, "acesso_pagina", origem="grupo").status_code == 204
    for _ in range(2):  # clicou 2 vezes
        _evento(http, "clique_download", origem="grupo")
    for _ in range(2):  # navegador pediu o arquivo 2 vezes
        r = http.get("/apk/latest", params={"v": "aaaaaaaa-1111", "o": "grupo"}, headers=ANDROID)
        assert r.status_code == 200 and r.headers["content-type"] == "application/vnd.android.package-archive"

    t = _resumo(http)["totais"]
    assert t == {"acesso_pagina": 1, "clique_download": 1, "download_iniciado": 1, "instalacao_confirmada": 0}

    # Outra pessoa só abriu a página: não vira download nem instalação.
    _evento(http, "acesso_pagina", visitante="bbbbbbbb-2222", headers=IPHONE)
    r = _resumo(http)
    assert r["totais"]["acesso_pagina"] == 2 and r["totais"]["download_iniciado"] == 1
    assert r["hoje"]["download_iniciado"] == 1 and r["ontem"]["download_iniciado"] == 0
    assert r["por_origem"]["grupo"]["download_iniciado"] == 1
    assert r["por_plataforma"]["iphone"]["acesso_pagina"] == 1


def test_instalacao_conta_uma_vez_por_aparelho_e_nao_vem_do_download(http):
    http.get("/apk/latest", params={"v": "cccccccc-3333"}, headers=ANDROID)
    assert _resumo(http)["totais"]["instalacao_confirmada"] == 0

    for _ in range(3):
        _evento(http, "instalacao_confirmada", visitante="dddddddd-4444", meio="apk")
    r = _resumo(http)
    assert r["totais"]["instalacao_confirmada"] == 1
    assert r["instalacoes_por_meio"] == {"apk": 1, "pwa": 0}


def test_atualizacao_do_app_e_retomada_nao_contam_como_download(http):
    assert http.get("/apk/BarberMove.apk", headers=ANDROID).status_code == 200  # caminho do aviso de atualização
    http.get("/apk/latest", headers={**ANDROID, "Range": "bytes=500-"})  # retomada
    assert _contar() == 0


def test_robo_e_tipo_forjado_sao_ignorados(http):
    http.get("/apk/latest", headers={"User-Agent": "WhatsApp/2.23"})
    http.get("/apk/latest", headers={"User-Agent": "facebookexternalhit/1.1"})
    assert _contar() == 0
    # download_iniciado só o servidor registra.
    assert _evento(http, "download_iniciado").status_code == 400
    assert http.post(EVENTO, content=b"lixo", headers=ANDROID).status_code == 400


def test_sendbeacon_texto_puro_e_aceito(http):
    r = http.post(EVENTO, content=b'{"tipo":"acesso_pagina","visitante":"eeeeeeee-5555"}',
                  headers={**ANDROID, "Content-Type": "text/plain;charset=UTF-8"})
    assert r.status_code == 204 and _contar() == 1


def test_sem_identificador_deduplica_por_aparelho_do_dia(http):
    for _ in range(3):
        http.get("/apk/latest", headers=ANDROID)
    assert _contar() == 1


def test_lgpd_nao_guarda_ip_nem_identificador_original(http):
    _evento(http, "acesso_pagina", visitante="ffffffff-6666-segredo")
    db = SessionLocal()
    try:
        e = db.query(models.EventoDownload).one()
        colunas = {c.name for c in models.EventoDownload.__table__.columns}
        assert not {"ip", "email", "usuario_id", "user_agent"} & colunas
        assert "segredo" not in e.visitante and len(e.visitante) == 32
    finally:
        db.close()


def test_dia_de_sao_paulo_serie_e_periodo_personalizado(http):
    hoje = agora_sp().date()
    ontem = hoje - timedelta(days=1)
    db = SessionLocal()
    try:
        db.add(models.EventoDownload(tipo="download_iniciado", criado_em=datetime.utcnow() - timedelta(days=1),
                                     dia_sp=ontem, origem="marketplace", plataforma="android",
                                     visitante="x" * 32, chave_dedup="teste:ontem"))
        db.commit()
    finally:
        db.close()
    http.get("/apk/latest", params={"v": "gggggggg-7777"}, headers=ANDROID)

    r = _resumo(http, periodo="7d")
    assert r["totais"]["download_iniciado"] == 2
    assert len(r["serie"]) == 7 and r["serie"][-1]["dia"] == hoje.isoformat()
    assert r["serie"][-1]["download_iniciado"] == 1 and r["serie"][-2]["download_iniciado"] == 1
    assert r["ontem"]["download_iniciado"] == 1 and r["hoje"]["download_iniciado"] == 1
    assert _resumo(http, periodo="ontem")["totais"]["download_iniciado"] == 1

    r = _resumo(http, periodo="personalizado", de=ontem.isoformat(), ate=ontem.isoformat())
    assert r["totais"]["download_iniciado"] == 1 and r["por_origem"]["marketplace"]["download_iniciado"] == 1
    adm = _admin()
    assert http.get(RESUMO, params={"periodo": "personalizado"}, headers=adm).status_code == 400
    assert http.get(RESUMO, params={"periodo": "x"}, headers=adm).status_code == 400

    ev = http.get("/admin/api/downloads/eventos", params={"periodo": "7d", "tipo": "download_iniciado"}, headers=adm).json()
    assert len(ev["itens"]) == 2 and set(ev["itens"][0]) == {"id", "tipo", "criado_em", "dia_sp", "origem", "plataforma", "meio"}


def test_sem_registros_nao_inventa_numeros(http):
    r = _resumo(http, periodo="30d")
    assert all(v == 0 for v in r["totais_gerais"].values())
    assert all(all(d[t] == 0 for t in r["totais"]) for d in r["serie"])
    assert r["registro_desde"] is None


def test_somente_admin_ve(http):
    assert http.get(RESUMO).status_code == 401
    for tipo, email in (("barbearia", "dono@t.com"), ("barbeiro", "frl@t.com"), ("cliente", "cli@t.com")):
        h = _usuario(tipo, email)[1]
        assert http.get(RESUMO, headers=h).status_code == 403
        assert http.get("/admin/api/downloads/eventos", headers=h).status_code == 403


def test_classificacao_de_origem():
    assert classificar_origem("grupo", "") == "grupo"
    assert classificar_origem("whatsapp", "") == "grupo"
    assert classificar_origem("facebook_marketplace", "") == "marketplace"
    assert classificar_origem("instagram", "") == "redes_sociais"
    assert classificar_origem("", "l.facebook.com") == "redes_sociais"
    assert classificar_origem("", "") == "link_direto"
    assert classificar_origem("", "www.google.com") == "outros"
    assert classificar_origem("panfleto", "") == "outros"


def test_pagina_baixar_mantem_link_e_tem_registro(http):
    html = http.get("/baixar").text
    assert 'href="/apk/latest"' in html and "estatisticas-download/evento" in html
    assert "ESTATÍSTICAS DE DOWNLOADS" in http.get("/admin/").text

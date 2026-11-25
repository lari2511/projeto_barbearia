"""
Aviso dos 30 dias grátis no Home do freelancer: GET /api/v1/cobrancas/gratuidade-candidatura.
Sempre o cálculo oficial (candidatura_vaga.fim_gratuidade, horário de SP, a partir do cadastro).

    .venv/Scripts/python -m pytest test_gratuidade_home.py -v
"""

from datetime import datetime, timedelta, timezone

from test_candidatura_paga_pix import (  # noqa: F401
    _definir_cadastro, _freelancer_base, _sp_para_utc, _usuario_db, ambiente, sem_rota_externa,
)
from app.vencimento_cadeiras import TZ_SP
from test_anuncio_vagas import _barbearia, _usuario
from app.cobrancas import candidatura_vaga

ROTA = "/api/v1/cobrancas/gratuidade-candidatura"


def _situacao(http, email, idade):
    fid, fh = _freelancer_base(email)
    _definir_cadastro(fid, datetime.utcnow() - idade)
    r = http.get(ROTA, headers=fh)
    assert r.status_code == 200, r.text
    return fid, fh, r.json()


def test_recem_cadastrado(ambiente):
    http, _ = ambiente
    _, _, s = _situacao(http, "novo@t.com", timedelta(minutes=1))
    assert s["em_gratuidade"] is True and s["dias_restantes"] == 30 and s["ultimos_dias"] is False
    assert s["dias_gratuitos"] == 30 and s["valor_taxa"] == 3.0


def test_10_dias_de_cadastro(ambiente):
    http, _ = ambiente
    _, _, s = _situacao(http, "dez@t.com", timedelta(days=10))
    assert s["em_gratuidade"] is True and s["dias_restantes"] == 20 and s["ultimos_dias"] is False


def test_27_dias_mostra_data_de_encerramento(ambiente):
    http, _ = ambiente
    fid, _, s = _situacao(http, "vinte7@t.com", timedelta(days=27))
    assert s["em_gratuidade"] is True and s["dias_restantes"] == 3 and s["ultimos_dias"] is True
    fim = candidatura_vaga.fim_gratuidade(_usuario_db(fid))
    assert s["fim_gratuidade"] == fim.isoformat() + "Z"
    fim_sp = fim.replace(tzinfo=timezone.utc).astimezone(TZ_SP)
    assert s["fim_gratuidade_texto"] == fim_sp.strftime("%d/%m/%Y às %H:%M")


def test_ultimo_dia(ambiente):
    http, _ = ambiente
    _, _, s = _situacao(http, "ultimo@t.com", timedelta(days=29, hours=12))
    assert s["em_gratuidade"] is True and s["dias_restantes"] == 1 and s["ultimos_dias"] is True


def test_mais_de_30_dias_encerrado(ambiente):
    http, _ = ambiente
    _, _, s = _situacao(http, "antigo@t.com", timedelta(days=30, minutes=1))
    assert s["em_gratuidade"] is False and s["dias_restantes"] == 0 and s["ultimos_dias"] is False
    assert s["fim_gratuidade_texto"]  # data em que acabou, para a mensagem de encerramento


def test_usuarios_antigos_cada_um_com_seu_prazo(ambiente):
    """Data e hora do cadastro em SP: 17/11 10:00 -> grátis até 17/12 10:00 (horário de SP)."""
    http, _ = ambiente
    fid, fh = _freelancer_base("sp@t.com")
    _definir_cadastro(fid, _sp_para_utc(2026, 11, 17, 10, 0))
    s = http.get(ROTA, headers=fh).json()
    assert s["fim_gratuidade_texto"] == "17/12/2026 às 10:00"

    textos = set()
    for i, dias in enumerate((2, 15, 40, 400)):
        _, _, s = _situacao(http, f"a{i}@t.com", timedelta(days=dias))
        textos.add(s["fim_gratuidade_texto"])
        assert s["em_gratuidade"] is (dias < 30)
    assert len(textos) == 4  # prazo individual


def test_consultar_nao_reinicia_o_prazo(ambiente):
    http, _ = ambiente
    fid, fh, antes = _situacao(http, "repete@t.com", timedelta(days=12))
    criado = _usuario_db(fid).criado_em
    for _ in range(3):
        assert http.get(ROTA, headers=fh).json()["fim_gratuidade"] == antes["fim_gratuidade"]
    assert _usuario_db(fid).criado_em == criado


def test_so_freelancer(ambiente):
    http, _ = ambiente
    loja = _barbearia("dono@t.com", 1)
    _, cliente_h = _usuario("cliente", "cli@t.com")
    assert http.get(ROTA, headers=loja["headers"]).status_code == 403
    assert http.get(ROTA, headers=cliente_h).status_code == 403

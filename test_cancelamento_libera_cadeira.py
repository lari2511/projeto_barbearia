"""
"Cancelar seleção" de diária confirmada: seleção encerrada + presença daquela diária encerrada +
chat inativo + cadeira livre NA HORA para nova vaga (vagas.encerrar_vinculo_da_diaria_cancelada).

    .venv/Scripts/python -m pytest test_cancelamento_libera_cadeira.py -v
"""

import threading
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from test_anuncio_vagas import (  # noqa: F401
    BASE, _barbearia, _chamar, _freelancer, _publicar, _resumo, _usuario, http, sem_rota_externa,
)
from app import models
from app.conexoes_diaria import CANCELADA_PELO_PROPRIETARIO
from app.database import SessionLocal
from app.main import app

LIVRE = models.StatusCadeira.DISPONIVEL
MENSAGEM = "Essa oportunidade não está mais ativa. Você continua livre para buscar novas oportunidades pelo BarberMove."


def _db(fn):
    db = SessionLocal()
    try:
        return fn(db)
    finally:
        db.close()


def _u(uid):
    return _db(lambda db: db.get(models.Usuario, uid))


def _vaga(vid):
    return _db(lambda db: db.get(models.CadeiraAcionada, vid))


def _cadeira(cid):
    return _db(lambda db: db.get(models.Cadeira, cid))


def _conexao(vid):
    return _db(lambda db: db.query(models.ConexaoDiaria).filter(models.ConexaoDiaria.vaga_id == vid).first())


def _notificacoes(uid):
    return _db(lambda db: db.query(models.Notificacao).filter(
        models.Notificacao.usuario_id == uid, models.Notificacao.tipo == "vaga_selecao_cancelada").all())


def _confirmada(http, loja, freelancer):
    """Passos 1 a 4: anuncia a cadeira, freelancer se candidata, é selecionado e confirma."""
    vaga = _publicar(http, loja, 1)[0]
    fid, fh = freelancer
    assert http.post(f"{BASE}/{vaga}/candidatar-se", headers=fh).status_code == 200
    r = http.post(f"{BASE}/{vaga}/escolher-freelancer", json={"barbeiro_id": fid}, headers=loja["headers"])
    assert r.status_code == 200, r.text
    r = http.post(f"{BASE}/{vaga}/confirmar-diaria", headers=fh)
    assert r.status_code == 200, r.text
    return vaga


def _cancelar(http, loja, vaga, **extra):
    return http.post(f"{BASE}/{vaga}/cancelar", headers=loja["headers"],
                     json={"motivo": "outro", "motivo_detalhe": "Mudança de planos", "confirmar_chegada": True, **extra})


def test_fluxo_completo_cadeira_livre(http):
    loja = _barbearia("dono@t.com", 1, status=LIVRE)
    fid, fh = _freelancer("f@t.com")
    vaga = _confirmada(http, loja, (fid, fh))
    cadeira_id = _vaga(vaga).cadeira_id

    # 4. presença vinculada à diária: freelancer presente e na cadeira da vaga
    assert _vaga(vaga).status == "ocupada_por_barbeiro"
    assert _cadeira(cadeira_id).freelancer_id == fid
    u = _u(fid)
    assert u.presente_em_local and u.barbearia_atual_id == loja["id"]
    assert _conexao(vaga).presenca_em is not None
    assert _resumo(http, loja)["vagas_disponiveis_para_anunciar"] == 0
    assert http.get(f"/api/v1/vagas/{vaga}/chat", headers=fh).json()["aberta"] is True

    # 5 e 6. cancelamento imediato
    r = _cancelar(http, loja, vaga)
    assert r.status_code == 200, r.text
    assert _vaga(vaga).status == "cancelada"

    # 7. cadeira 1 livre na hora, sem ação do freelancer (12)
    c = _cadeira(cadeira_id)
    assert c.status == LIVRE and c.freelancer_id is None and c.chamado_id is None
    u = _u(fid)
    assert not u.presente_em_local and u.barbearia_atual_id is None and u.saida_pendente is None
    assert _resumo(http, loja)["vagas_disponiveis_para_anunciar"] == 1

    # Histórico preservado: conexão cancelada pelo proprietário, com saída registrada e autor.
    con = _conexao(vaga)
    assert con.status == CANCELADA_PELO_PROPRIETARIO and con.saida_em is not None
    ev = _db(lambda db: db.query(models.EventoSelecaoVaga).filter(models.EventoSelecaoVaga.vaga_id == vaga).all())[-1]
    assert ev.autor_id == loja["dono_id"] and ev.criado_em is not None
    assert _db(lambda db: db.query(models.CadeiraAcionadaCandidatura).filter(models.CadeiraAcionadaCandidatura.vaga_id == vaga).count()) == 1

    # 8. notificação ao freelancer com a mensagem pedida
    avisos = _notificacoes(fid)
    assert len(avisos) == 1 and MENSAGEM in avisos[0].mensagem

    # 9. some de "Você foi escolhido"
    r = http.get("/api/v1/vagas/minhas-selecoes", headers=fh)
    assert r.status_code == 200 and r.json() == []

    # 10. chat inativo: lê o histórico, não envia
    assert http.get(f"/api/v1/vagas/{vaga}/chat", headers=fh).json()["aberta"] is False
    assert http.post(f"/api/v1/vagas/{vaga}/chat", json={"mensagem": "oi"}, headers=fh).status_code == 409

    # 11. nova vaga na MESMA cadeira
    nova = _publicar(http, loja, 1)[0]
    assert _vaga(nova).cadeira_id == cadeira_id


def test_cadeira_bloqueada_aguardando_desbloqueio(http):
    """Confirmada mas ainda sem desbloqueio: presença da diária acaba e a cadeira anuncia de novo."""
    loja = _barbearia("dono@t.com", 1)  # cadeira bloqueada
    fid, fh = _freelancer("f@t.com")
    vaga = _confirmada(http, loja, (fid, fh))
    assert _vaga(vaga).status == "aguardando_desbloqueio"
    assert _u(fid).presente_em_local

    assert _cancelar(http, loja, vaga).status_code == 200
    assert not _u(fid).presente_em_local
    assert _publicar(http, loja, 1)


def test_cancelamento_repetido_processa_uma_vez(http):
    loja = _barbearia("dono@t.com", 1, status=LIVRE)
    fid, fh = _freelancer("f@t.com")
    vaga = _confirmada(http, loja, (fid, fh))
    assert _cancelar(http, loja, vaga).status_code == 200
    assert _cancelar(http, loja, vaga).status_code == 409
    assert len(_notificacoes(fid)) == 1
    assert _db(lambda db: db.query(models.EventoSelecaoVaga).filter(
        models.EventoSelecaoVaga.vaga_id == vaga, models.EventoSelecaoVaga.tipo == "CANCELADO_PELO_PROPRIETARIO").count()) == 1


def test_cancelamentos_simultaneos(http):
    loja = _barbearia("dono@t.com", 1, status=LIVRE)
    fid, fh = _freelancer("f@t.com")
    vaga = _confirmada(http, loja, (fid, fh))
    largada = threading.Barrier(3)
    resultados = []

    def cancelar():
        cliente = TestClient(app)
        largada.wait()
        resultados.append(_cancelar(cliente, loja, vaga).status_code)

    threads = [threading.Thread(target=cancelar) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(resultados) == [200, 409, 409]
    assert len(_notificacoes(fid)) == 1
    assert not _u(fid).presente_em_local
    assert _cadeira(_vaga(vaga).cadeira_id).freelancer_id is None


def test_freelancer_sai_ao_mesmo_tempo_que_o_dono_cancela(http):
    """Freelancer fica offline e o dono cancela em seguida: estado final coerente nos dois lados."""
    loja = _barbearia("dono@t.com", 1, status=LIVRE)
    fid, fh = _freelancer("f@t.com")
    vaga = _confirmada(http, loja, (fid, fh))
    assert http.post(f"/api/v1/freelancer/{fid}/alterar-status", json={"status": "offline"}, headers=fh).status_code == 200
    assert _cancelar(http, loja, vaga).status_code == 200
    assert not _u(fid).presente_em_local
    assert _resumo(http, loja)["vagas_disponiveis_para_anunciar"] == 1


def test_presenca_anterior_a_diaria_nao_e_mexida(http):
    """Já estava presente antes de confirmar: só a cadeira da vaga é liberada."""
    loja = _barbearia("dono@t.com", 1, status=LIVRE)
    fid, fh = _freelancer("f@t.com")
    vaga = _publicar(http, loja, 1)[0]
    assert http.post(f"{BASE}/{vaga}/candidatar-se", headers=fh).status_code == 200
    assert http.post(f"{BASE}/{vaga}/escolher-freelancer", json={"barbeiro_id": fid}, headers=loja["headers"]).status_code == 200

    def presente_antes(db):
        u = db.get(models.Usuario, fid)
        u.presente_em_local, u.barbearia_atual_id = True, loja["id"]
        u.horario_chegada = datetime.utcnow() - timedelta(hours=2)
        db.commit()
    _db(presente_antes)

    assert http.post(f"{BASE}/{vaga}/confirmar-diaria", headers=fh).status_code == 200
    assert _cancelar(http, loja, vaga).status_code == 200
    u = _u(fid)
    assert u.presente_em_local and u.barbearia_atual_id == loja["id"]
    assert _cadeira(_vaga(vaga).cadeira_id).freelancer_id is None
    assert _resumo(http, loja)["vagas_disponiveis_para_anunciar"] == 1


def test_com_cliente_na_fila_termina_atendimento_mas_cadeira_ja_libera(http):
    loja = _barbearia("dono@t.com", 1, status=LIVRE)
    fid, fh = _freelancer("f@t.com")
    vaga = _confirmada(http, loja, (fid, fh))

    def chamado_ativo(db):
        cliente = models.Usuario(nome="cli", email="cli@t.com", senha_hash="x", tipo="cliente")
        db.add(cliente)
        db.flush()
        db.add(models.Chamado(cliente_id=cliente.id, barbeiro_id=fid, barbearia_id=loja["id"],
                              servico_id=loja["servico_id"], status="em_atendimento"))
        db.commit()
    _db(chamado_ativo)

    assert _cancelar(http, loja, vaga).status_code == 200
    u = _u(fid)
    assert u.presente_em_local and u.saida_pendente == "offline" and not u.disponivel
    assert _cadeira(_vaga(vaga).cadeira_id).freelancer_id is None
    assert _resumo(http, loja)["vagas_disponiveis_para_anunciar"] == 1


def test_cancelar_antes_da_confirmacao_nao_mexe_em_presenca(http):
    loja = _barbearia("dono@t.com", 1, status=LIVRE)
    fid, fh = _freelancer("f@t.com")
    vaga = _publicar(http, loja, 1)[0]
    assert http.post(f"{BASE}/{vaga}/candidatar-se", headers=fh).status_code == 200
    assert http.post(f"{BASE}/{vaga}/escolher-freelancer", json={"barbeiro_id": fid}, headers=loja["headers"]).status_code == 200
    assert _cancelar(http, loja, vaga).status_code == 200
    assert not _u(fid).presente_em_local
    assert _publicar(http, loja, 1)


def test_avaliacoes_ja_liberadas_continuam_sem_duplicar(http):
    loja = _barbearia("dono@t.com", 1, status=LIVRE)
    fid, fh = _freelancer("f@t.com")
    vaga = _confirmada(http, loja, (fid, fh))
    antes = http.get("/api/v1/avaliacoes/pendentes-diaria", headers=fh).json()
    assert _cancelar(http, loja, vaga).status_code == 200
    depois = http.get("/api/v1/avaliacoes/pendentes-diaria", headers=fh).json()
    assert depois == antes  # cancelamento não cria nem apaga avaliação
    assert _db(lambda db: db.query(models.AvaliacaoBarbearia).count()) == 0


# Desistência do freelancer depois de confirmar: mesma limpeza do cancelamento do dono.

def test_desistencia_encerra_presenca_e_libera_cadeira(http):
    loja = _barbearia("dono@t.com", 1)  # bloqueada: confirmada fica aguardando_desbloqueio
    fid, fh = _freelancer("f@t.com")
    vaga = _confirmada(http, loja, (fid, fh))
    assert _vaga(vaga).status == "aguardando_desbloqueio" and _u(fid).presente_em_local

    r = http.post(f"{BASE}/{vaga}/desistir-diaria", json={"motivo": "Imprevisto"}, headers=fh)
    assert r.status_code == 200, r.text
    u = _u(fid)
    assert not u.presente_em_local and u.barbearia_atual_id is None
    assert _conexao(vaga).saida_em is not None
    assert _resumo(http, loja)["vagas_disponiveis_para_anunciar"] == 1
    assert _publicar(http, loja, 1)
    # Clique repetido não processa de novo.
    assert http.post(f"{BASE}/{vaga}/desistir-diaria", headers=fh).status_code == 200
    assert _db(lambda db: db.query(models.EventoSelecaoVaga).filter(
        models.EventoSelecaoVaga.vaga_id == vaga, models.EventoSelecaoVaga.tipo == "DESISTENCIA_PELO_FREELANCER").count()) == 1


def test_desistencia_com_presenca_anterior_mantem_presenca(http):
    loja = _barbearia("dono@t.com", 1)
    fid, fh = _freelancer("f@t.com")
    vaga = _publicar(http, loja, 1)[0]
    assert http.post(f"{BASE}/{vaga}/candidatar-se", headers=fh).status_code == 200
    assert http.post(f"{BASE}/{vaga}/escolher-freelancer", json={"barbeiro_id": fid}, headers=loja["headers"]).status_code == 200

    def presente_antes(db):
        u = db.get(models.Usuario, fid)
        u.presente_em_local, u.barbearia_atual_id = True, loja["id"]
        u.horario_chegada = datetime.utcnow() - timedelta(hours=2)
        db.commit()
    _db(presente_antes)

    assert http.post(f"{BASE}/{vaga}/confirmar-diaria", headers=fh).status_code == 200
    assert http.post(f"{BASE}/{vaga}/desistir-diaria", headers=fh).status_code == 200
    assert _u(fid).presente_em_local

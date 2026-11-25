"""
Aviso de atualização: /versao-app.json servido sem cache (o app consulta para saber se há versão nova).

    .venv/Scripts/python -m pytest test_versao_app.py -v
"""
import json
import pathlib

from fastapi.testclient import TestClient

from app.main import app

ARQUIVO = pathlib.Path("app") / "static" / "versao-app.json"


def test_versao_app_sem_cache():
    criado = not ARQUIVO.exists()
    if criado:
        ARQUIVO.write_text(json.dumps({"versao": "teste", "versao_importante": 1}), encoding="utf-8")
    try:
        r = TestClient(app).get("/versao-app.json?t=123")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/json")
        assert "no-store" in r.headers["cache-control"]
        dados = r.json()
        assert dados["versao"] and isinstance(dados["versao_importante"], int)
    finally:
        if criado:
            ARQUIVO.unlink()

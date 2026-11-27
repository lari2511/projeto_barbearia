"""
Verificação de e-mail por código no cadastro de FREELANCER e PROPRIETÁRIO (2026-11-27).

Fluxo (antes de a conta existir):
1. POST /api/v1/cadastro/email/enviar-codigo {email}: gera um código de 6 dígitos, válido por
   10 minutos, e manda por e-mail. Pedir de novo invalida os códigos anteriores do e-mail
   (espera mínima entre pedidos: REENVIO_SEGUNDOS).
2. POST /api/v1/cadastro/email/verificar-codigo {email, codigo}: código certo, no prazo e ainda
   não usado -> marcado como usado (não serve de novo) e o servidor devolve um comprovante
   assinado (`verificacao_email`, válido por COMPROVANTE_MINUTOS).
3. O cadastro (cadastro-rapido e rotas antigas de barbeiro/barbearia) só cria a conta com o
   comprovante do MESMO e-mail. Cliente continua sem essa etapa.

O código nunca é guardado em texto: só o HMAC (chave do servidor + e-mail + código).
"""

import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from jose import JWTError, jwt
from pydantic import BaseModel, EmailStr
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.database import get_db
from app.limite_requisicoes import limitar_por_ip
from app.seguranca import SECRET_KEY, mascarar_email

logger = logging.getLogger(__name__)

TIPOS_COM_VERIFICACAO = ("barbeiro", "barbearia")
VALIDADE_MINUTOS = 10
REENVIO_SEGUNDOS = 60
MAX_TENTATIVAS = 5
COMPROVANTE_MINUTOS = 60
FINALIDADE = "verificacao_email_cadastro"
# Chave própria: o comprovante nunca vale como token de acesso.
_CHAVE_COMPROVANTE = f"{SECRET_KEY}:verificacao-email"
_ALGORITMO = "HS256"

MENSAGEM_SEM_VERIFICACAO = "Confirme seu e-mail com o código que enviamos antes de concluir o cadastro."

router = APIRouter(prefix="/api/v1/cadastro/email", tags=["Cadastro"])

limite_envio = limitar_por_ip("email_codigo_envio", 15, 60 * 60)
limite_verificacao = limitar_por_ip("email_codigo_verificacao", 40, 15 * 60)


def _normalizar(email: str) -> str:
    return (email or "").strip().lower()


def _hash(email: str, codigo: str) -> str:
    return hmac.new(SECRET_KEY.encode(), f"{email}:{codigo}".encode(), hashlib.sha256).hexdigest()


def _agora() -> datetime:
    return datetime.utcnow()


def emitir_comprovante(email: str) -> str:
    agora = _agora()
    return jwt.encode(
        {"sub": _normalizar(email), "fin": FINALIDADE, "iat": agora,
         "exp": agora + timedelta(minutes=COMPROVANTE_MINUTOS)},
        _CHAVE_COMPROVANTE, algorithm=_ALGORITMO,
    )


def comprovante_valido(comprovante: Optional[str], email: str) -> bool:
    if not comprovante:
        return False
    try:
        dados = jwt.decode(comprovante, _CHAVE_COMPROVANTE, algorithms=[_ALGORITMO])
    except JWTError:
        return False
    return dados.get("fin") == FINALIDADE and dados.get("sub") == _normalizar(email)


def exigir_email_verificado(tipo: str, email: str, comprovante: Optional[str]) -> None:
    """Freelancer e proprietário só criam conta com o e-mail confirmado por código."""
    if tipo in TIPOS_COM_VERIFICACAO and not comprovante_valido(comprovante, email):
        raise HTTPException(status_code=400, detail=MENSAGEM_SEM_VERIFICACAO)


def _enviar(email: str, codigo: str) -> bool:
    from app.email_send import enviar_codigo_verificacao

    return enviar_codigo_verificacao(email, codigo, VALIDADE_MINUTOS)


class PedidoCodigo(BaseModel):
    email: EmailStr


class ConfirmacaoCodigo(BaseModel):
    email: EmailStr
    codigo: str


@router.post("/enviar-codigo", dependencies=[Depends(limite_envio)])
def enviar_codigo(dados: PedidoCodigo, db: Session = Depends(get_db)):
    email = _normalizar(dados.email)
    if db.query(models.Usuario.id).filter(func.lower(models.Usuario.email) == email).first():
        raise HTTPException(status_code=400, detail="Este e-mail já está cadastrado.")

    agora = _agora()
    ultimo = db.query(models.CodigoVerificacaoEmail).filter(
        models.CodigoVerificacaoEmail.email == email,
    ).order_by(models.CodigoVerificacaoEmail.id.desc()).first()
    if ultimo is not None and ultimo.criado_em and (agora - ultimo.criado_em).total_seconds() < REENVIO_SEGUNDOS:
        espera = REENVIO_SEGUNDOS - int((agora - ultimo.criado_em).total_seconds())
        raise HTTPException(status_code=429, detail=f"Aguarde {espera} s para pedir um novo código.")

    # Código novo invalida os anteriores deste e-mail (códigos antigos não valem mais).
    db.query(models.CodigoVerificacaoEmail).filter(
        models.CodigoVerificacaoEmail.email == email,
        models.CodigoVerificacaoEmail.usado_em.is_(None),
        models.CodigoVerificacaoEmail.invalidado.isnot(True),
    ).update({models.CodigoVerificacaoEmail.invalidado: True}, synchronize_session=False)

    codigo = f"{secrets.randbelow(10 ** 6):06d}"
    registro = models.CodigoVerificacaoEmail(
        email=email, codigo_hash=_hash(email, codigo), criado_em=agora,
        expira_em=agora + timedelta(minutes=VALIDADE_MINUTOS), tentativas=0, invalidado=False,
    )
    db.add(registro)
    db.commit()

    if not _enviar(email, codigo):
        registro.invalidado = True
        db.commit()
        logger.error("[verificacao_email] falha ao enviar código para %s", mascarar_email(email))
        raise HTTPException(status_code=503, detail="Não foi possível enviar o código agora. Tente novamente.")
    logger.info("[verificacao_email] código enviado para %s", mascarar_email(email))
    return {"enviado": True, "validade_minutos": VALIDADE_MINUTOS, "reenvio_segundos": REENVIO_SEGUNDOS}


@router.post("/verificar-codigo", dependencies=[Depends(limite_verificacao)])
def verificar_codigo(dados: ConfirmacaoCodigo, db: Session = Depends(get_db)):
    email = _normalizar(dados.email)
    codigo = "".join(ch for ch in (dados.codigo or "") if ch.isdigit())
    agora = _agora()

    registro = db.query(models.CodigoVerificacaoEmail).filter(
        models.CodigoVerificacaoEmail.email == email,
        models.CodigoVerificacaoEmail.usado_em.is_(None),
        models.CodigoVerificacaoEmail.invalidado.isnot(True),
    ).order_by(models.CodigoVerificacaoEmail.id.desc()).with_for_update().first()
    if registro is None or registro.expira_em <= agora:
        raise HTTPException(status_code=400, detail="Código expirado ou inválido. Peça um novo código.")

    registro.tentativas = (registro.tentativas or 0) + 1
    if registro.tentativas > MAX_TENTATIVAS:
        registro.invalidado = True
        db.commit()
        raise HTTPException(status_code=400, detail="Muitas tentativas. Peça um novo código.")
    if len(codigo) != 6 or not hmac.compare_digest(registro.codigo_hash, _hash(email, codigo)):
        db.commit()
        raise HTTPException(status_code=400, detail="Código incorreto. Confira o e-mail e tente de novo.")

    # Uso único: só marca se ainda não foi usado (dois envios simultâneos não passam os dois).
    marcado = db.query(models.CodigoVerificacaoEmail).filter(
        models.CodigoVerificacaoEmail.id == registro.id,
        models.CodigoVerificacaoEmail.usado_em.is_(None),
    ).update({models.CodigoVerificacaoEmail.usado_em: agora}, synchronize_session=False)
    db.commit()
    if marcado == 0:
        raise HTTPException(status_code=400, detail="Código expirado ou inválido. Peça um novo código.")
    return {"verificado": True, "verificacao_email": emitir_comprovante(email)}

# --- ARQUIVO: app/email.py ---
# Módulo de envio de e-mail usando fastapi-mail

import os
from .seguranca import mascarar_email
from fastapi_mail import FastMail, MessageSchema, ConnectionConfig, MessageType
from pydantic import EmailStr
from dotenv import load_dotenv
from pathlib import Path
from typing import Optional
import requests

load_dotenv()


def env_bool(key: str, default: bool = False) -> bool:
    """Parseia booleanos do .env de forma robusta."""
    val = os.getenv(key)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "t", "yes", "y", "on"}


def _first_env(*keys: str, default: str = "") -> str:
    for key in keys:
        value = os.getenv(key)
        if value:
            return value.strip()
    return default


def _looks_local_url(value: str) -> bool:
    lowered = (value or "").strip().lower()
    return any(token in lowered for token in ("localhost", "127.0.0.1", "0.0.0.0"))


def _resolve_public_api_base(default: str = "http://localhost:8000") -> str:
    api_url = _first_env("PUBLIC_API_URL", "API_URL")
    if api_url:
        return api_url.rstrip("/")

    railway_domain = _first_env("RAILWAY_PUBLIC_DOMAIN", "RAILWAY_STATIC_URL")
    if railway_domain:
        return f"https://{railway_domain.rstrip('/')}"

    return default


# Configuração usando as variáveis do .env (Resend usa STARTTLS na porta 587)
conf = ConnectionConfig(
    MAIL_USERNAME=_first_env("MAIL_USERNAME", "SMTP_USER"),
    MAIL_PASSWORD=_first_env("MAIL_PASSWORD", "SMTP_PASSWORD"),
    MAIL_FROM=_first_env("MAIL_FROM", "SMTP_FROM", "MAIL_USERNAME", "SMTP_USER"),
    MAIL_FROM_NAME=os.getenv("MAIL_FROM_NAME", "BarberMove"),
    MAIL_PORT=int(_first_env("MAIL_PORT", "SMTP_PORT", default="587")),
    MAIL_SERVER=_first_env("MAIL_SERVER", "SMTP_HOST"),
    MAIL_STARTTLS=env_bool("MAIL_STARTTLS", True),
    MAIL_SSL_TLS=env_bool("MAIL_SSL_TLS", False),
    USE_CREDENTIALS=env_bool("USE_CREDENTIALS", True),
    VALIDATE_CERTS=env_bool("VALIDATE_CERTS", True),
    TEMPLATE_FOLDER=Path(__file__).parent / 'templates',
)

fm = FastMail(conf)


def _brevo_api_key() -> str:
    return _first_env("BREVO_API_KEY", "SENDINBLUE_API_KEY")


def _brevo_sender_email() -> str:
    return _first_env("BREVO_SENDER_EMAIL", "MAIL_FROM", "SMTP_FROM")


def _brevo_sender_name() -> str:
    return _first_env("BREVO_SENDER_NAME", "MAIL_FROM_NAME", default="BarberMove")


def _send_via_brevo_api(
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> bool:
    api_key = _brevo_api_key()
    sender_email = _brevo_sender_email()
    if not api_key or not sender_email:
        return False

    payload = {
        "sender": {"name": _brevo_sender_name(), "email": sender_email},
        "to": [{"email": to_email}],
        "subject": subject,
        "htmlContent": html_body,
        "textContent": text_body,
    }
    headers = {
        "api-key": api_key,
        "Content-Type": "application/json",
    }

    try:
        response = requests.post(
            "https://api.brevo.com/v3/smtp/email",
            json=payload,
            headers=headers,
            timeout=20,
        )
        if response.status_code in (200, 201, 202):
            print(f"✅ [BREVO API] E-mail enviado para {mascarar_email(to_email)}")
            return True

        print(
            f"❌ [BREVO API] Falha no envio para {to_email}: "
            f"HTTP {response.status_code} - {response.text}"
        )
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"❌ [BREVO API] Exceção no envio para {mascarar_email(to_email)}: {exc}")
        return False


def _resend_api_key() -> str:
    return _first_env("RESEND_API_KEY")


def _resend_from_email() -> str:
    return _first_env("RESEND_FROM", "MAIL_FROM", "SMTP_FROM", default="onboarding@resend.dev")


def _send_via_resend_api(
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> bool:
    api_key = _resend_api_key()
    if not api_key:
        return False

    payload = {
        "from": _resend_from_email(),
        "to": [to_email],
        "subject": subject,
        "html": html_body,
        "text": text_body,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        response = requests.post(
            "https://api.resend.com/emails",
            json=payload,
            headers=headers,
            timeout=20,
        )
        if response.status_code in (200, 201, 202):
            print(f"✅ [RESEND API] E-mail enviado para {mascarar_email(to_email)}")
            return True

        print(
            f"❌ [RESEND API] Falha no envio para {to_email}: "
            f"HTTP {response.status_code} - {response.text}"
        )
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"❌ [RESEND API] Exceção no envio para {mascarar_email(to_email)}: {exc}")
        return False


def _build_verification_link(token_verification: str) -> str:
    verification_link_base = os.getenv("VERIFICATION_LINK_BASE", "").strip()
    public_api_base = _resolve_public_api_base()

    if verification_link_base and not (_looks_local_url(verification_link_base) and public_api_base != "http://localhost:8000"):
        if "{token}" in verification_link_base:
            return verification_link_base.format(token=token_verification)
        if verification_link_base.endswith("token="):
            return f"{verification_link_base}{token_verification}"
        return f"{verification_link_base.rstrip('/')}/api/v1/email/verificar?token={token_verification}"

    return f"{public_api_base.rstrip('/')}/api/v1/email/verificar?token={token_verification}"

async def send_verification_email(email_to: EmailStr, token_verification: str, user_name: str = "Usuário"):
    """Envia o e-mail de verificação com logs verbosos para debug."""
    # Link aponta direto para a API que processa a verificação.
    verify_link = _build_verification_link(token_verification)

    template_body = {
        "link": verify_link,
        "user_name": user_name,
        "app_name": "BarberMove",
        "support_email": "suporte@barbermovie.com",
    }

    subject = "BarberMove - Confirme seu cadastro"
    html_body = (
        f"<p>Olá, {user_name}!</p>"
        f"<p>Confirme seu email para ativar a conta.</p>"
        f"<p><a href='{verify_link}'>Verificar email</a></p>"
        f"<p>Ou copie e cole no navegador: {verify_link}</p>"
    )
    text_body = (
        f"Olá, {user_name}!\n"
        "Confirme seu email para ativar a conta.\n"
        f"Link: {verify_link}\n"
    )

    # Produção em Railway: prioriza API HTTP (Brevo/Resend).
    # Se não houver API key, cai automaticamente no SMTP configurado (ex.: Gmail App Password).
    if _send_via_brevo_api(
        to_email=str(email_to),
        subject=subject,
        html_body=html_body,
        text_body=text_body,
    ):
        return True

    if _send_via_resend_api(
        to_email=str(email_to),
        subject=subject,
        html_body=html_body,
        text_body=text_body,
    ):
        return True

    message = MessageSchema(
        subject=subject,
        recipients=[email_to],
        template_body=template_body,
        subtype=MessageType.html,
    )

    print(f"--- [DEBUG E-MAIL] Iniciando envio para: {mascarar_email(email_to)} ---")
    print(f"--- [DEBUG E-MAIL] Link de verificação: {verify_link}")
    try:
        await fm.send_message(message, template_name="verification.html")
        print(f"--- [DEBUG E-MAIL] Sucesso! E-mail enviado para {mascarar_email(email_to)} ---")
        return True
    except Exception as e:
        print("\n--- [DEBUG E-MAIL] ERRO CRÍTICO ---")
        print(f"Não foi possível enviar o e-mail para {mascarar_email(email_to)}")
        print(f"Erro: {e}")
        print("Tentar fallback SMTP simples...")
        print("------------------------------------\n")

        try:
            from .email_utils import send_email
            return send_email(
                subject=subject,
                to_email=email_to,
                html_body=html_body,
                text_body=text_body,
            )
        except Exception as fallback_error:  # noqa: BLE001
            print(f"❌ Fallback SMTP simples também falhou: {fallback_error}")
            return False


async def send_welcome_email(email_to: EmailStr, user_name: str = "Usuário"):
    """
    Envia um e-mail de boas-vindas após verificação.
    
    Args:
        email_to: Email do destinatário
        user_name: Nome do usuário
    """
    template_body = {
        "user_name": user_name,
        "app_name": "BarberMove",
        "login_url": f"{os.getenv('FRONTEND_URL', 'http://localhost:5173')}/login",
    }

    message = MessageSchema(
        subject="Bem-vindo ao BarberMove!",
        recipients=[email_to],
        template_body=template_body,
        subtype=MessageType.html
    )

    try:
        print(f"📧 Enviando boas-vindas para {mascarar_email(email_to)}...")
        await fm.send_message(message, template_name="welcome.html")
        print(f"✅ Email de boas-vindas enviado para {mascarar_email(email_to)}!")
        return True
    except Exception as e:
        print(f"❌ Erro ao enviar email de boas-vindas para {mascarar_email(email_to)}: {str(e)}")
        try:
            from .email_utils import send_email

            html_body = (
                f"<p>Olá, {user_name}!</p>"
                "<p>Seu cadastro no BarberMove foi concluído.</p>"
            )
            text_body = f"Olá, {user_name}! Seu cadastro no BarberMove foi concluído."
            return send_email(
                subject="Bem-vindo ao BarberMove!",
                to_email=email_to,
                html_body=html_body,
                text_body=text_body,
            )
        except Exception:
            return False


async def send_perfil_awaiting_approval_email(email_to: EmailStr, user_name: str = "Usuário", user_type: str = "barbeiro"):
    """
    Envia email informando que o perfil está aguardando avaliação.
    
    Args:
        email_to: Email do destinatário
        user_name: Nome do usuário
        user_type: Tipo de usuário (barbeiro, barbearia)
    """
    tipo_label = "barbeiro" if user_type == "barbeiro" else "barbearia"
    
    template_body = {
        "user_name": user_name,
        "user_type": tipo_label,
        "app_name": "BarberMove",
        "support_email": "suporte@barbermovie.com",
    }

    message = MessageSchema(
        subject=f"BarberMove - Seu perfil de {tipo_label} está em avaliação",
        recipients=[email_to],
        template_body=template_body,
        subtype=MessageType.html
    )

    try:
        print(f"📧 Enviando email de avaliação pendente para {mascarar_email(email_to)}...")
        await fm.send_message(message, template_name="awaiting_approval.html")
        print(f"✅ Email de avaliação enviado para {mascarar_email(email_to)}!")
        return True
    except Exception as e:
        print(f"❌ Erro ao enviar email de avaliação para {mascarar_email(email_to)}: {str(e)}")
        try:
            from .email_utils import send_email

            html_body = (
                f"<p>Olá, {user_name}!</p>"
                f"<p>Seu perfil de {tipo_label} está em avaliação.</p>"
            )
            text_body = f"Olá, {user_name}! Seu perfil de {tipo_label} está em avaliação."
            return send_email(
                subject=f"BarberMove - Seu perfil de {tipo_label} está em avaliação",
                to_email=email_to,
                html_body=html_body,
                text_body=text_body,
            )
        except Exception:
            return False


async def send_perfil_approved_email(email_to: EmailStr, user_name: str = "Usuário", user_type: str = "barbeiro"):
    """
    Envia email confirmando aprovação do perfil.
    
    Args:
        email_to: Email do destinatário
        user_name: Nome do usuário
        user_type: Tipo de usuário (barbeiro, barbearia)
    """
    tipo_label = "barbeiro" if user_type == "barbeiro" else "barbearia"
    
    template_body = {
        "user_name": user_name,
        "user_type": tipo_label,
        "app_name": "BarberMove",
        "login_url": f"{os.getenv('FRONTEND_URL', 'http://localhost:5173')}",
        "support_email": "suporte@barbermovie.com",
    }

    message = MessageSchema(
        subject=f"🎉 BarberMove - Seu perfil de {tipo_label} foi aprovado!",
        recipients=[email_to],
        template_body=template_body,
        subtype=MessageType.html
    )

    try:
        print(f"📧 Enviando email de aprovação para {mascarar_email(email_to)}...")
        await fm.send_message(message, template_name="profile_approved.html")
        print(f"✅ Email de aprovação enviado para {mascarar_email(email_to)}!")
        return True
    except Exception as e:
        print(f"❌ Erro ao enviar email de aprovação para {mascarar_email(email_to)}: {str(e)}")
        try:
            from .email_utils import send_email

            html_body = (
                f"<p>Olá, {user_name}!</p>"
                f"<p>Seu perfil de {tipo_label} foi aprovado.</p>"
            )
            text_body = f"Olá, {user_name}! Seu perfil de {tipo_label} foi aprovado."
            return send_email(
                subject=f"🎉 BarberMove - Seu perfil de {tipo_label} foi aprovado!",
                to_email=email_to,
                html_body=html_body,
                text_body=text_body,
            )
        except Exception:
            return False


def enviar_codigo_verificacao(email_to: str, codigo: str, validade_minutos: int = 10) -> bool:
    """Código de 6 dígitos do cadastro (Brevo -> Resend -> SMTP, via email_utils.send_email)."""
    from .email_utils import send_email

    subject = f"BarberMove - seu código de verificação: {codigo}"
    html_body = (
        "<div style='font-family:Arial,sans-serif;max-width:420px'>"
        "<p>Olá!</p>"
        "<p>Use o código abaixo para confirmar seu e-mail no BarberMove:</p>"
        f"<p style='font-size:30px;font-weight:bold;letter-spacing:6px;margin:18px 0'>{codigo}</p>"
        f"<p>O código vale por {validade_minutos} minutos. Se você não pediu este código, ignore este e-mail.</p>"
        "</div>"
    )
    text_body = (
        f"Seu código de verificação do BarberMove é {codigo}.\n"
        f"Ele vale por {validade_minutos} minutos. Se você não pediu este código, ignore este e-mail.\n"
    )
    try:
        return bool(send_email(subject=subject, to_email=str(email_to), html_body=html_body, text_body=text_body))
    except Exception as exc:  # noqa: BLE001
        print(f"❌ [CODIGO E-MAIL] Falha no envio para {mascarar_email(str(email_to))}: {exc}")
        return False

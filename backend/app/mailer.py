import os
import smtplib
import ssl
from html import escape
from pathlib import Path
from email.message import EmailMessage
from email.utils import parseaddr
from urllib.parse import urlsplit

from email_validator import EmailNotValidError, validate_email


LOGO_PATH = Path(__file__).resolve().parent / "assets" / "laitled-logo.png"


class MailerConfigurationError(Exception):
    pass


class MailDeliveryError(Exception):
    pass


def send_temporary_password(email: str, username: str, temporary_password: str) -> None:
    host = os.getenv("SMTP_HOST", "").strip()
    sender = os.getenv("SMTP_FROM", "").strip()
    smtp_username = os.getenv("SMTP_USERNAME", "").strip()
    smtp_password = os.getenv("SMTP_PASSWORD", "")
    app_url = os.getenv("APP_URL", "http://localhost:5173").strip()
    use_ssl = os.getenv("SMTP_USE_SSL", "false").strip().lower() in {"1", "true", "yes"}
    use_starttls = os.getenv("SMTP_STARTTLS", "true").strip().lower() in {"1", "true", "yes"}

    try:
        port = int(os.getenv("SMTP_PORT", "587"))
    except ValueError as exc:
        raise MailerConfigurationError("SMTP_PORT debe ser un número válido") from exc

    if not host or not sender:
        raise MailerConfigurationError("Falta configurar SMTP_HOST o SMTP_FROM")
    if "\r" in sender or "\n" in sender:
        raise MailerConfigurationError("SMTP_FROM contiene caracteres no válidos")
    sender_address = parseaddr(sender)[1]
    try:
        validate_email(sender_address, check_deliverability=False)
    except EmailNotValidError as exc:
        raise MailerConfigurationError("SMTP_FROM no contiene un correo válido") from exc
    if not 1 <= port <= 65535:
        raise MailerConfigurationError("SMTP_PORT está fuera de rango")
    if not use_ssl and not use_starttls:
        raise MailerConfigurationError("El correo SMTP debe usar TLS o SSL")
    if bool(smtp_username) != bool(smtp_password):
        raise MailerConfigurationError("SMTP_USERNAME y SMTP_PASSWORD deben configurarse juntos")

    parsed_app_url = urlsplit(app_url)
    if parsed_app_url.scheme not in {"http", "https"} or not parsed_app_url.netloc:
        raise MailerConfigurationError("APP_URL debe ser una dirección HTTP o HTTPS válida")
    if not LOGO_PATH.is_file():
        raise MailerConfigurationError("No se encontró el logotipo para el correo")

    safe_username = escape(username, quote=True)
    safe_password = escape(temporary_password, quote=True)
    safe_app_url = escape(app_url, quote=True)
    plain_body = (
        "LAITLED — Acceso al sistema\n\n"
        f"Hola, {username}.\n"
        "Se creó o restableció el acceso a LAITLED.\n\n"
        f"Usuario: {username}\n"
        f"Contraseña temporal: {temporary_password}\n\n"
        f"Ingresa al sistema: {app_url}\n\n"
        "Al iniciar sesión, el sistema te pedirá crear una contraseña nueva. "
        "Si no solicitaste este acceso, contacta al administrador."
    )
    html_body = f"""\
<!doctype html>
<html lang="es">
  <body style="margin:0;padding:0;background-color:#eef2f5;color:#17324d;font-family:Arial,Helvetica,sans-serif;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#eef2f5;">
      <tr>
        <td align="center" style="padding:32px 12px;">
          <table role="presentation" width="640" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:640px;background-color:#ffffff;border-radius:18px;overflow:hidden;">
            <tr>
              <td bgcolor="#153653" style="padding:24px 28px;">
                <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                  <tr>
                    <td width="220" valign="middle" style="padding-right:22px;">
                      <img src="cid:laitled-logo" width="190" alt="LAIT-LED, dedicados a iluminar el mundo" style="display:block;width:190px;max-width:100%;height:auto;background-color:#ffffff;border-radius:8px;">
                    </td>
                    <td valign="middle">
                      <p style="margin:0 0 12px;color:#a9c5d9;font-size:12px;font-weight:bold;letter-spacing:2px;">ACCESO SEGURO</p>
                      <p style="margin:0 0 8px;color:#ffffff;font-size:25px;font-weight:bold;">Sistema LAITLED</p>
                      <p style="margin:0;color:#d2e0ea;font-size:15px;">Información de tu cuenta</p>
                      <p style="margin:16px 0 0;color:#9cc51b;font-size:20px;line-height:8px;">━━━━━━<span style="color:#f3a517;">━━</span></p>
                    </td>
                  </tr>
                </table>
              </td>
            </tr>
            <tr>
              <td style="padding:34px 32px 30px;">
                <p style="margin:0 0 12px;color:#7a8b99;font-size:12px;font-weight:bold;letter-spacing:1.8px;">BIENVENIDA A LAITLED</p>
                <h1 style="margin:0 0 22px;color:#17324d;font-size:29px;line-height:1.25;">Tu cuenta ya está preparada.</h1>
                <p style="margin:0 0 10px;color:#526477;font-size:16px;line-height:1.5;">Hola, {safe_username}.</p>
                <p style="margin:0 0 24px;color:#526477;font-size:16px;line-height:1.5;">Ya puedes ingresar al sistema con estos datos:</p>
                <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#f7f9fb;border:1px solid #e1e8ee;border-radius:12px;">
                  <tr>
                    <td style="padding:20px 22px 10px;color:#718399;font-size:11px;font-weight:bold;letter-spacing:1.6px;">DATOS DE ACCESO</td>
                  </tr>
                  <tr><td style="padding:0 22px;"><div style="border-top:1px solid #e1e8ee;"></div></td></tr>
                  <tr>
                    <td style="padding:16px 22px 12px;">
                      <p style="margin:0 0 6px;color:#718399;font-size:11px;font-weight:bold;letter-spacing:1.1px;">USUARIO</p>
                      <p style="margin:0;color:#17324d;font-size:18px;font-weight:bold;">{safe_username}</p>
                    </td>
                  </tr>
                  <tr><td style="padding:0 22px;"><div style="border-top:1px solid #e1e8ee;"></div></td></tr>
                  <tr>
                    <td style="padding:14px 22px 20px;">
                      <p style="margin:0 0 6px;color:#718399;font-size:11px;font-weight:bold;letter-spacing:1.1px;">CONTRASEÑA TEMPORAL</p>
                      <p style="margin:0;color:#17324d;font-size:18px;font-weight:bold;word-break:break-all;">{safe_password}</p>
                    </td>
                  </tr>
                </table>
                <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top:24px;">
                  <tr>
                    <td align="center" bgcolor="#9cc51b" style="border-radius:8px;">
                      <a href="{safe_app_url}" style="display:block;padding:17px 20px;color:#18324a;font-size:15px;font-weight:bold;text-decoration:none;">INGRESAR AL SISTEMA</a>
                    </td>
                  </tr>
                </table>
                <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top:20px;background-color:#fff9e9;border-left:5px solid #f3a517;">
                  <tr>
                    <td style="padding:14px 16px;">
                      <p style="margin:0 0 5px;color:#59471e;font-size:14px;font-weight:bold;">Por seguridad</p>
                      <p style="margin:0;color:#665a40;font-size:13px;line-height:1.5;">Al ingresar, el sistema te pedirá crear una contraseña personal.</p>
                    </td>
                  </tr>
                </table>
                <p style="margin:24px 0 0;padding-top:18px;border-top:1px solid #e6ebef;color:#728194;font-size:12px;line-height:1.6;">Si no solicitaste este acceso, contacta al administrador.<br><span style="color:#9aa7b4;">LAITLED · Dedicados a iluminar el mundo</span></p>
              </td>
            </tr>
          </table>
        </td>
      </tr>
    </table>
  </body>
</html>
"""

    message = EmailMessage()
    message["Subject"] = "Acceso al sistema LAITLED"
    message["From"] = sender
    message["To"] = email
    message.set_content(plain_body)
    message.add_alternative(html_body, subtype="html")
    html_part = message.get_payload()[-1]
    html_part.add_related(
        LOGO_PATH.read_bytes(),
        maintype="image",
        subtype="png",
        cid="<laitled-logo>",
        disposition="inline",
        filename=LOGO_PATH.name,
    )

    try:
        if use_ssl:
            with smtplib.SMTP_SSL(
                host,
                port,
                timeout=20,
                context=ssl.create_default_context(),
            ) as smtp:
                _send_message(smtp, message, smtp_username, smtp_password)
        else:
            with smtplib.SMTP(host, port, timeout=20) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                _send_message(smtp, message, smtp_username, smtp_password)
    except (OSError, smtplib.SMTPException, ssl.SSLError) as exc:
        raise MailDeliveryError("No se pudo entregar el correo por SMTP") from exc


def _send_message(
    smtp: smtplib.SMTP,
    message: EmailMessage,
    smtp_username: str,
    smtp_password: str,
) -> None:
    if smtp_username:
        smtp.login(smtp_username, smtp_password)
    refused_recipients = smtp.send_message(message)
    if refused_recipients:
        raise smtplib.SMTPRecipientsRefused(refused_recipients)

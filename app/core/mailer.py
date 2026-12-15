import smtplib
import ssl
from email.message import EmailMessage
from app.core.config import get_settings


def send_password_reset(to_email: str, link: str):
    config = get_settings()
    if not config.smtp_host or not config.smtp_sender:
        raise RuntimeError('Servidor de e-mail não configurado')
    mail = EmailMessage()
    mail['From'] = config.smtp_sender
    mail['To'] = to_email
    mail['Subject'] = 'Sol - recuperação de senha'
    mail.set_content(f'Solicitação de recuperação de senha. Use o link uma única vez: {link}\nSe não solicitou, ignore.\n')
    with smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=10) as smtp:
        if config.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if config.smtp_username:
            smtp.login(config.smtp_username, config.smtp_password.get_secret_value())
        smtp.send_message(mail)

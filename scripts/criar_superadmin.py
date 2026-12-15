import argparse
import getpass
import os
import sys
from datetime import timedelta
from sqlalchemy import select
from app.core.security import hash_password
from app.models.database import SessionLocal
from app.models.entities import Contador, utcnow


def main():
    parser = argparse.ArgumentParser(description='Cria o primeiro Super Admin após alembic upgrade head')
    parser.add_argument('--email', required=True)
    parser.add_argument('--escritorio', default='Administração Sol MEI')
    parser.add_argument('--responsavel', default='Administrador')
    args = parser.parse_args()
    senha = os.environ.get('SUPERADMIN_PASSWORD') or getpass.getpass('Senha do Super Admin (12+ caracteres): ')
    with SessionLocal() as db:
        if db.scalar(select(Contador.id).where(Contador.email == args.email.strip().lower())):
            sys.exit('E-mail já cadastrado. Não alterado.')
        account = Contador(nome_escritorio=args.escritorio, responsavel=args.responsavel,
            documento='00000000000', email=args.email.strip().lower(), senha_hash=hash_password(senha),
            plano_nome='Admin', limite_meis=0, valor_mensal_centavos=0,
            assinatura_expira_em=utcnow()+timedelta(days=36500), ativo=True, is_superadmin=True)
        db.add(account)
        db.commit()
        print(f'Super Admin criado: {account.email} (id={account.id})')


if __name__ == '__main__':
    main()

import argparse
from datetime import timedelta
from sqlalchemy import delete, func, select
from app.core.config import get_settings
from app.models.database import SessionLocal
from app.models.entities import Auditoria, PasswordReset, utcnow


def purge_expired(*, executar=False):
    now = utcnow()
    audit_cutoff = now - timedelta(days=get_settings().audit_retention_days)
    reset_cutoff = now - timedelta(days=30)
    with SessionLocal() as db:
        audits = db.scalar(select(func.count(Auditoria.id)).where(Auditoria.timestamp < audit_cutoff)) or 0
        tokens = db.scalar(select(func.count(PasswordReset.id)).where(PasswordReset.expira_em < reset_cutoff)) or 0
        if executar:
            db.execute(delete(Auditoria).where(Auditoria.timestamp < audit_cutoff))
            db.execute(delete(PasswordReset).where(PasswordReset.expira_em < reset_cutoff))
            db.commit()
        return {'auditorias':audits,'tokens_recuperacao':tokens,'executado':executar}


def main():
    parser=argparse.ArgumentParser(description='Retenção de auditoria e tokens expirados (simulação por padrão)')
    parser.add_argument('--executar',action='store_true')
    args=parser.parse_args()
    print(purge_expired(executar=args.executar))


if __name__=='__main__':
    main()

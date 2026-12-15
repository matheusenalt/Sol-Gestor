from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.entities import Contador


def lock_contador(db: Session, contador_id: int) -> Contador | None:
    if db.get_bind().dialect.name == 'sqlite':
        db.connection().exec_driver_sql('BEGIN IMMEDIATE')
        return db.get(Contador, contador_id)
    return db.scalar(select(Contador).where(Contador.id == contador_id).with_for_update())

from datetime import datetime, date
from zoneinfo import ZoneInfo

BR_TZ = ZoneInfo("America/Sao_Paulo")

def hoje_br() -> date:
    return datetime.now(BR_TZ).date()

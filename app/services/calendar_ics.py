from datetime import date, datetime, timedelta, timezone
from uuid import uuid5, NAMESPACE_URL


def escape_ics(value: str):
    return str(value).replace('\\','\\\\').replace(';','\\;').replace(',','\\,').replace('\r','').replace('\n','\\n')


def build_calendar(office_id: int, items: list[dict]):
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    lines = ['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Sol MEI SaaS//Calendario//PT-BR','CALSCALE:GREGORIAN']
    for item in items:
        day = item['vence_em']
        if isinstance(day, str):
            day = date.fromisoformat(day)
        uid = uuid5(NAMESPACE_URL, f"{office_id}:{item['id']}:obrigacao")
        lines += ['BEGIN:VEVENT',f'UID:{uid}@sol-mei',f'DTSTAMP:{stamp}',
                  f"DTSTART;VALUE=DATE:{day:%Y%m%d}",f"DTEND;VALUE=DATE:{(day + timedelta(days=1)):%Y%m%d}",
                  f"SUMMARY:{escape_ics(item['titulo'])}", 'END:VEVENT']
    lines.append('END:VCALENDAR')
    return ('\r\n'.join(lines)+'\r\n').encode('utf8')

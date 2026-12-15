import json
import logging
import re
from datetime import datetime, timezone

logger = logging.getLogger('sol.request')
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(message)s'))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def safe_path(path: str) -> str:
    path = path.split('?', 1)[0]
    path = re.sub(r'\b\d{8,14}\b', ':documento', path)
    path = re.sub(r'(?<=/)\d+(?=/|$)', ':id', path)
    return path[:200]


def access_event(method: str, path: str, status: int, duration_ms: int):
    record = {'ts': datetime.now(timezone.utc).isoformat(timespec='seconds'),
              'method': method[:8], 'route': safe_path(path),
              'status': status, 'duration_ms': duration_ms}
    logger.info(json.dumps(record, ensure_ascii=False, separators=(',', ':')))

from collections import defaultdict, deque
from threading import Lock
from functools import lru_cache
from hashlib import sha256
from time import monotonic
from fastapi import HTTPException, Request
from app.core.config import get_settings


class MemoryRateLimiter:
    def __init__(self, limit=30, window=60):
        self.limit, self.window = limit, window
        self._hits = defaultdict(deque)
        self._lock = Lock()

    def enforce(self, key: str):
        now = monotonic()
        with self._lock:
            times = self._hits[key]
            while times and times[0] <= now - self.window:
                times.popleft()
            if len(times) >= self.limit:
                raise HTTPException(429, 'Muitas consultas. Tente novamente mais tarde.', headers={'Retry-After': str(self.window)})
            times.append(now)
            if len(self._hits) > 10_000:
                self._hits = defaultdict(deque, {k: v for k, v in self._hits.items() if v and v[-1] > now - self.window})


REDIS_WINDOW_LUA = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""


@lru_cache(maxsize=4)
def _redis_client(url: str):
    try:
        import redis
    except ImportError as exc:
        raise RuntimeError('Instale redis para configurar REDIS_RATE_LIMIT_URL') from exc
    return redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)


def _enforce_ip(key: str, local: MemoryRateLimiter):
    redis_url = get_settings().redis_rate_limit_url.get_secret_value()
    if not redis_url:
        local.enforce(key)
        return
    client = _redis_client(redis_url)
    digest = sha256(key.encode()).hexdigest()
    try:
        current = client.eval(REDIS_WINDOW_LUA, 1, 'sol:rl:' + digest, local.window)
    except Exception as exc:
        raise HTTPException(503, 'Limitação de acesso temporariamente indisponível') from exc
    if int(current) > local.limit:
        raise HTTPException(429, 'Muitas consultas. Tente novamente mais tarde.',
                            headers={'Retry-After': str(local.window)})


public_limiter = MemoryRateLimiter(20, 60)
auth_limiter = MemoryRateLimiter(10, 60)


def public_rate_limit(request: Request):
    ip = request.client.host if request.client else 'unknown'
    _enforce_ip(f'{ip}:public', public_limiter)


def auth_rate_limit(request: Request):
    ip = request.client.host if request.client else 'unknown'
    _enforce_ip(f'{ip}:auth', auth_limiter)


class ProgressiveEmailLimiter:
    def __init__(self):
        self._failures = {}
        self._lock = Lock()

    def check(self, key: str):
        now = monotonic()
        with self._lock:
            count, locked_until, last = self._failures.get(key, (0, 0, 0))
            if locked_until > now:
                raise HTTPException(429, 'Muitas tentativas. Aguarde antes de tentar novamente.',
                                    headers={'Retry-After': str(max(1, int(locked_until - now) + 1))})
            if now - last > 3600:
                self._failures.pop(key, None)

    def fail(self, key: str):
        now = monotonic()
        with self._lock:
            count, _, last = self._failures.get(key, (0, 0, 0))
            count = count + 1 if now - last <= 3600 else 1
            delay = min(900, 2 ** min(count - 4, 9)) if count >= 5 else 0
            self._failures[key] = (count, now + delay, now)
            if len(self._failures) > 10000:
                self._failures = {k: v for k,v in self._failures.items() if now-v[2]<3600}

    def success(self, key: str):
        with self._lock:
            self._failures.pop(key, None)


email_login_limiter = ProgressiveEmailLimiter()

EMAIL_PROGRESSIVE_LUA = """
local operation = ARGV[1]
local now = tonumber(redis.call('TIME')[1])
if operation == 'success' then
    redis.call('DEL', KEYS[1])
    return 0
end
local data = redis.call('HMGET', KEYS[1], 'count', 'locked', 'last')
local count = tonumber(data[1]) or 0
local locked = tonumber(data[2]) or 0
local last = tonumber(data[3]) or 0
if operation == 'check' then
    return math.max(0, locked - now)
end
if now - last > 3600 then count = 0 end
count = count + 1
local delay = 0
if count >= 5 then
    delay = math.min(900, math.pow(2, math.min(count - 4, 9)))
end
redis.call('HMSET', KEYS[1], 'count', count, 'locked', now + delay, 'last', now)
redis.call('EXPIRE', KEYS[1], 4500)
return delay
"""


class SharedProgressiveEmailLimiter(ProgressiveEmailLimiter):
    def _shared(self, operation: str, key: str):
        url = get_settings().redis_rate_limit_url.get_secret_value()
        if not url:
            return None
        try:
            client = _redis_client(url)
            redis_key = 'sol:email:' + sha256(key.encode()).hexdigest()
            return int(client.eval(EMAIL_PROGRESSIVE_LUA, 1, redis_key, operation))
        except Exception as exc:
            raise HTTPException(503, 'Proteção de autenticação temporariamente indisponível') from exc

    def check(self, key: str):
        seconds = self._shared('check', key)
        if seconds is None:
            return super().check(key)
        if seconds:
            raise HTTPException(429, 'Muitas tentativas. Aguarde antes de tentar novamente.',
                                headers={'Retry-After': str(seconds)})

    def fail(self, key: str):
        if self._shared('fail', key) is None:
            return super().fail(key)

    def success(self, key: str):
        if self._shared('success', key) is None:
            return super().success(key)


email_login_limiter = SharedProgressiveEmailLimiter()
email_reset_limiter = SharedProgressiveEmailLimiter()

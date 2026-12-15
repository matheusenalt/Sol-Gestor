from pathlib import Path
from time import perf_counter
from app.core.logging_safe import logger as access_logger, safe_path
import json
import secrets
from sqlalchemy import text as sql_text
from sqlalchemy.exc import SQLAlchemyError
from fastapi import HTTPException
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from urllib.parse import urlsplit
from app.core.config import get_settings
from fastapi.staticfiles import StaticFiles
from app.routers import public, auth, admin, clientes, operacional, web_views, legado_operacao, privacidade, escritorio


def create_app():
    settings = get_settings()
    app = FastAPI(title='Sol MEI SaaS', version='1.2.0',
                  docs_url='/docs' if settings.docs_enabled else None,
                  redoc_url='/redoc' if settings.docs_enabled else None,
                  openapi_url='/openapi.json' if settings.docs_enabled else None,
                  description='API B2B para escritórios de contabilidade, com segregação por tenant e valores em centavos.')
    host = urlsplit(settings.public_base_url).hostname
    hosts = [host, *(h.strip() for h in settings.allowed_hosts.split(',') if h.strip())]
    if not settings.cookie_secure:
        hosts.extend(['testserver', 'localhost', '127.0.0.1'])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(dict.fromkeys(hosts)))

    @app.middleware('http')
    async def security_headers(request: Request, call_next):
        if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
            origin = request.headers.get('origin')
            if origin and origin.rstrip('/') != settings.public_base_url:
                return JSONResponse({'detail': 'Origem não autorizada'}, status_code=403)
        response = await call_next(request)
        headers = {
            'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'",
            'X-Content-Type-Options': 'nosniff',
            'X-Frame-Options': 'DENY',
            'Referrer-Policy': 'strict-origin-when-cross-origin'
        }
        if settings.cookie_secure:
            headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
        response.headers.update(headers)
        return response

    @app.middleware('http')
    async def structured_access_log(request: Request, call_next):
        started = perf_counter()
        request_id = secrets.token_hex(8)
        response = await call_next(request)
        route = request.scope.get('route')
        route_pattern = getattr(route, 'path', safe_path(request.url.path))
        access_logger.info(json.dumps({
            'request_id': request_id,
            'method': request.method,
            'route': route_pattern,
            'status': response.status_code,
            'duration_ms': round((perf_counter()-started)*1000, 1),
        }, ensure_ascii=False))
        response.headers['X-Request-ID'] = request_id
        return response

    app.mount('/static', StaticFiles(directory=str(Path(__file__).resolve().parent / 'static')), name='static')
    app.include_router(public.router)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(clientes.router)
    app.include_router(operacional.router)
    app.include_router(legado_operacao.router)
    app.include_router(privacidade.router)
    app.include_router(escritorio.router)
    app.include_router(web_views.router)

    @app.get('/health', tags=['Sistema'])
    def health():
        from app.models.database import SessionLocal
        try:
            with SessionLocal() as session:
                session.execute(sql_text('SELECT 1')).scalar_one()
        except SQLAlchemyError:
            raise HTTPException(status_code=503, detail='Banco de dados indisponível')
        return {'status': 'ok', 'database': 'ok'}

    return app


app = create_app()

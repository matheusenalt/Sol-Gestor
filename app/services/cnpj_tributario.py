import httpx
from copy import deepcopy
from threading import Lock
from time import monotonic
from app.core.config import get_settings
from fastapi import HTTPException
from app.services.validacao import cnpj_valid, normalize_doc

API = 'https://brasilapi.com.br/api'
_cache: dict[str, tuple[float, object]] = {}
_cache_lock = Lock()


def _cached(path: str):
    now = monotonic()
    with _cache_lock:
        entry = _cache.get(path)
        if entry and entry[0] > now:
            return deepcopy(entry[1])
        if entry:
            _cache.pop(path, None)
    return None


def _remember(path: str, value):
    settings = get_settings()
    if settings.public_cache_ttl_sec == 0:
        return
    now = monotonic()
    with _cache_lock:
        if len(_cache) >= settings.public_cache_max_entries:
            for key, item in list(_cache.items()):
                if item[0] <= now:
                    _cache.pop(key, None)
            if len(_cache) >= settings.public_cache_max_entries:
                _cache.pop(next(iter(_cache)))
        _cache[path] = (now + settings.public_cache_ttl_sec, deepcopy(value))



async def _query(path: str):
    cached = _cached(path)
    if cached is not None:
        return cached
    try:
        async with httpx.AsyncClient(timeout=9, follow_redirects=False) as client:
            response = await client.get(API + path, headers={'Accept': 'application/json', 'User-Agent': 'SolMEISaaS/1.0'})
            if response.status_code == 404:
                raise HTTPException(404, 'Registro não encontrado')
            response.raise_for_status()
            data = response.json()
            _remember(path, data)
            return data
    except (httpx.RequestError, httpx.HTTPStatusError, ValueError) as exc:
        raise HTTPException(503, 'Serviço externo indisponível; tente novamente') from exc


async def consulta_cnpj(cnpj: str):
    cnpj = normalize_doc(cnpj)
    if not cnpj_valid(cnpj):
        raise HTTPException(422, 'CNPJ inválido')
    data = await _query('/cnpj/v1/' + cnpj)
    mei = data.get('opcao_pelo_mei')
    return {
        'cnpj': cnpj,
        'razao_social': data.get('razao_social') or '',
        'nome_fantasia': data.get('nome_fantasia') or '',
        'situacao_cadastral': data.get('descricao_situacao_cadastral') or '',
        'cnae_principal': {'codigo': data.get('cnae_fiscal'), 'descricao': data.get('cnae_fiscal_descricao')},
        'cnaes_secundarios': data.get('cnaes_secundarios') or [],
        'enquadramento_mei': 'SIM' if mei is True else 'NÃO' if mei is False else 'NÃO INFORMADO',
        'fonte': 'BrasilAPI (informação cadastral; não substitui validação oficial)',
    }


async def consulta_ncm(codigo: str):
    codigo = normalize_doc(codigo)
    if not 2 <= len(codigo) <= 8:
        raise HTTPException(422, 'Código NCM deve conter entre 2 e 8 dígitos')
    data = await _query('/ncm/v1/' + codigo if len(codigo) == 8 else '/ncm/v1?search=' + codigo)
    if isinstance(data, list):
        items = data[:50]
    elif isinstance(data, dict):
        items = [data]
    else:
        raise HTTPException(503, 'Resposta tributária inesperada')
    return {
        'resultados': [{'codigo': x.get('codigo'), 'descricao': x.get('descricao'), 'data_inicio': x.get('data_inicio'), 'data_fim': x.get('data_fim')} for x in items],
        'orientacao': 'NCM descreve a mercadoria, mas não determina CST ou cClassTrib isoladamente. Confira regime tributário, tipo de operação, vigência e tabela oficial aplicável antes da emissão.',
        'cst': None, 'cClassTrib': None, 'classificacao_automatica': False,
        'fonte': 'BrasilAPI/NCM',
        'tabela_oficial_cst_cclasstrib': 'https://dfe-portal.svrs.rs.gov.br/CFF/ClassificacaoTributaria',
    }

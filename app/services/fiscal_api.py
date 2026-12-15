from fastapi import HTTPException
from app.services.fiscal.base import ProvedorIndisponivel, RejeicaoFiscal
from app.services.fiscal.nfe_terceiros import NfeTerceiros
from app.services.fiscal.nfse_nacional import NfseNacional
from app.core.config import get_settings


async def emitir_nota(payload: dict, idempotency_key: str) -> dict:
    tipo = payload.get('tipo')
    settings = get_settings()
    if tipo == 'NFS-e':
        if not settings.nfse_emissao_habilitada:
            raise HTTPException(503, 'NFS-e ainda não homologada: emissão desabilitada')
        provider = NfseNacional()
    elif tipo == 'NF-e':
        if not settings.nfe_habilitada:
            raise HTTPException(503, 'NF-e ainda não homologada: emissão desabilitada')
        provider = NfeTerceiros()
    else:
        raise HTTPException(422, 'Tipo fiscal não suportado')
    try:
        result = await provider.emitir(payload, idempotency_key)
    except ProvedorIndisponivel as exc:
        raise HTTPException(503, str(exc)) from exc
    except RejeicaoFiscal as exc:
        raise HTTPException(422, str(exc)) from exc
    return {'provedor': result.provedor, 'status': result.status, 'id_externo': result.id_externo,
            'chave_acesso': result.chave_acesso, 'xml': result.xml}

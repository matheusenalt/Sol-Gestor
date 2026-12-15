from fastapi import APIRouter, Depends, HTTPException
from app.core.config import get_settings
from app.core.rate_limit import public_rate_limit
from app.services.cnpj_tributario import consulta_cnpj, consulta_ncm

router = APIRouter(prefix='/api/public', tags=['Ferramentas públicas'], dependencies=[Depends(public_rate_limit)])


@router.get('/cnpj/{cnpj}', summary='Consulta pública de CNPJ')
async def cnpj(cnpj: str):
    if get_settings().demo_mode:
        raise HTTPException(503, "Consulta externa desativada no laboratório.")
    return await consulta_cnpj(cnpj)


@router.get('/ncm/{codigo}', summary='Consulta pública de NCM e orientação CST/cClassTrib')
async def ncm(codigo: str):
    if get_settings().demo_mode:
        raise HTTPException(503, "Consulta externa desativada no laboratório.")
    return await consulta_ncm(codigo)

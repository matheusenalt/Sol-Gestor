from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


class ProvedorIndisponivel(RuntimeError):
    pass


class RejeicaoFiscal(RuntimeError):
    pass


@dataclass(frozen=True)
class ResultadoFiscal:
    provedor: str
    status: str
    id_externo: str = ''
    chave_acesso: str | None = None
    xml: bytes | None = None
    dados: dict[str, Any] | None = None


@runtime_checkable
class ProvedorFiscal(Protocol):
    async def emitir(self, payload: dict, idempotency_key: str) -> ResultadoFiscal: ...
    async def consultar(self, identificador: str) -> ResultadoFiscal: ...
    async def cancelar(self, identificador: str, payload: dict) -> ResultadoFiscal: ...
    async def listar_recebidas(self, nsu: str, cnpj: str) -> list[ResultadoFiscal]: ...

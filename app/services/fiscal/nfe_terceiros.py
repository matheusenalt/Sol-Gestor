import re
import httpx
from app.core.config import get_settings
from app.services.fiscal.base import ProvedorIndisponivel, RejeicaoFiscal, ResultadoFiscal

# Documentação de NF-e (modelo 55): https://doc.focusnfe.com.br/docs/operacoes-disponiveis-na-api
# PlugNotas: https://atendimento.tecnospeed.com.br/hc/pt-br/articles/23715383551767-Primeiros-Passos-com-o-Plugnotas


class NfeTerceiros:
    def __init__(self, client: httpx.AsyncClient | None = None):
        self.settings = get_settings()
        self.client = client

    async def emitir(self, payload: dict, idempotency_key: str) -> ResultadoFiscal:
        if not self.settings.nfe_habilitada:
            raise ProvedorIndisponivel('Emissão NF-e desabilitada por padrão')
        if self.settings.nfe_provider != 'focus':
            raise ProvedorIndisponivel('Provedor de NF-e não homologado; PlugNotas é uma etapa futura')
        token = self.settings.nfe_token.get_secret_value()
        if not token or not re.fullmatch(r'[A-Za-z0-9_-]{8,100}', idempotency_key):
            raise ProvedorIndisponivel('Credencial ou referência fiscal inválida')
        url = 'https://homologacao.focusnfe.com.br/v2/nfe' if self.settings.nfe_ambiente == 'homologacao' else 'https://api.focusnfe.com.br/v2/nfe'
        async def make(client):
            return await client.post(url, params={'ref': idempotency_key}, json=payload, auth=(token, ''), timeout=20)
        if self.client is None:
            async with httpx.AsyncClient(follow_redirects=False) as client:
                response = await make(client)
        else:
            response = await make(self.client)
        if response.status_code >= 500:
            raise ProvedorIndisponivel('Provedor NF-e temporariamente indisponível')
        if response.status_code >= 400:
            raise RejeicaoFiscal(f'NF-e rejeitada (HTTP {response.status_code})')
        obj = response.json()
        return ResultadoFiscal('focus', str(obj.get('status', 'processando')), str(idempotency_key), dados=obj)

    async def consultar(self, identificador: str) -> ResultadoFiscal:
        raise ProvedorIndisponivel('Consulta NF-e pendente de homologação')

    async def cancelar(self, identificador: str, payload: dict) -> ResultadoFiscal:
        raise ProvedorIndisponivel('Cancelamento NF-e pendente de homologação')

    async def listar_recebidas(self, nsu: str, cnpj: str) -> list[ResultadoFiscal]:
        raise ProvedorIndisponivel('Distribuição NF-e indisponível neste driver')

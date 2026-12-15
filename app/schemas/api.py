from datetime import datetime, date, timezone
from typing import Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator, field_validator
from app.core.money import to_centavos
from app.services.validacao import normalize_doc, cpf_valid, cnpj_valid


class ClienteIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={'examples': [{'nome': 'Maria Silva', 'tipo_pessoa': 'CNPJ', 'documento': '11.222.333/0001-81', 'razao_social': 'Maria Silva Serviços', 'telefone': '31999998888', 'honorarios': '150,00'}]})
    nome: str = Field(min_length=2, max_length=180)
    tipo_pessoa: Literal['CNPJ', 'CPF'] = 'CNPJ'
    documento: str
    razao_social: str = Field(default='', max_length=200)
    fantasia: str = Field(default='', max_length=200)
    telefone: str = Field(default='', max_length=30)
    email: str = Field(default='', max_length=254)
    honorarios: str = '0,00'
    abertura_em: date | None = None

    @model_validator(mode='after')
    def check_document(self):
        self.documento = normalize_doc(self.documento)
        if (self.tipo_pessoa == 'CNPJ' and not cnpj_valid(self.documento)) or (self.tipo_pessoa == 'CPF' and not cpf_valid(self.documento)):
            raise ValueError(f'{self.tipo_pessoa} inválido')
        if to_centavos(self.honorarios) < 0:
            raise ValueError('Honorários não podem ser negativos')
        return self


class ClienteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    nome: str
    tipo_pessoa: str
    documento: str
    razao_social: str
    fantasia: str
    telefone: str
    email: str
    honorarios_centavos: int
    abertura_em: date | None = None


class RevisaoTransacaoIn(BaseModel):
    decisao: Literal['receita', 'ignorar']
    competencia: str | None = Field(default=None, pattern=r'^\d{4}-(0[1-9]|1[0-2])$')
    confirmar_faturamento: bool = False


class CompetenciaIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={'examples': [{'competencia': '2026-11', 'faturamento': '6.750,00', 'das_enviado': True, 'das_pago': False, 'honorarios_pagos': False}]})
    competencia: str = Field(pattern=r'^\d{4}-(0[1-9]|1[0-2])$')
    faturamento: str = '0,00'
    das_enviado: bool = False
    das_vencimento: date | None = None
    das_pago: bool = False
    honorarios_pagos: bool = False
    extratos_recebidos: bool = False
    observacoes: str = Field(default='', max_length=2000)


class PlanoIn(BaseModel):
    @model_validator(mode='before')
    @classmethod
    def convert_currency(cls, value):
        if isinstance(value, dict) and 'valor_mensal_reais' in value:
            value = value.copy()
            value['valor_mensal_centavos'] = to_centavos(value.pop('valor_mensal_reais'))
        return value

    @field_validator('plano_nome')
    @classmethod
    def plan_name(cls, value):
        from app.core.planos import planos
        if value not in (*planos(), 'Personalizado'):
            raise ValueError('Plano inválido; utilize Starter 20, Pro 100, Scale 500 ou Personalizado')
        return value

    @field_validator('assinatura_expira_em')
    @classmethod
    def as_utc(cls, value):
        from zoneinfo import ZoneInfo
        if value.tzinfo:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
        return value.replace(tzinfo=ZoneInfo('America/Sao_Paulo')).astimezone(timezone.utc).replace(tzinfo=None)

    plano_nome: str = Field(max_length=80, min_length=1)
    limite_meis: int = Field(ge=0, le=1_000_000)
    valor_mensal_centavos: int = Field(ge=0)
    assinatura_expira_em: datetime
    ativo: bool


def validate_password_bytes(value: str) -> str:
    if len(value) < 12 or len(value.encode('utf-8')) > 72:
        raise ValueError('A senha deve ter pelo menos 12 caracteres e no máximo 72 bytes UTF-8')
    return value


class AdminCreate(BaseModel):
    nome_escritorio: str = Field(min_length=2, max_length=180)
    responsavel: str = Field(min_length=2, max_length=180)
    documento: str
    email: EmailStr
    senha: str = Field(min_length=12)

    _senha_bytes = field_validator('senha')(validate_password_bytes)
    plano: PlanoIn


class CadastroIn(BaseModel):
    nome_escritorio: str = Field(min_length=2, max_length=180)
    responsavel: str = Field(min_length=2, max_length=180)
    documento: str
    email: EmailStr
    senha: str = Field(min_length=12)

    _senha_bytes = field_validator('senha')(validate_password_bytes)
    plano_nome: Literal['Starter 20', 'Pro 100', 'Scale 500'] = 'Starter 20'
    consentimento_privacidade: bool = False


class ChangePasswordIn(BaseModel):
    senha_atual: str
    nova_senha: str = Field(min_length=12)
    _nova_senha_bytes = field_validator('nova_senha')(validate_password_bytes)


class ResetRequestIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=25, max_length=256)
    nova_senha: str = Field(min_length=12)
    _nova_senha_bytes = field_validator('nova_senha')(validate_password_bytes)


class LoginIn(BaseModel):
    email: EmailStr
    senha: str


class EmitirNotaIn(BaseModel):
    model_config = ConfigDict(json_schema_extra={'examples': [{'cliente_mei_id': 1, 'tipo': 'NFS-e', 'referencia': '2026-11', 'tomador': {'documento': '11.444.777/0001-61', 'razao_social': 'Empresa Exemplo'}, 'servico': {'descricao': 'Serviços administrativos', 'valor_centavos': 15000}}]})
    cliente_mei_id: int
    tipo: Literal['NFS-e', 'NF-e']
    referencia: str = Field(pattern=r'^\d{4}-(0[1-9]|1[0-2])$')
    tomador: dict
    servico: dict
    certificado_escritorio_id: int | None = None
    certificado_cliente_id: int | None = None
    senha_pfx: str | None = Field(default=None, max_length=256, exclude=True)
    dps_xml_base64: str | None = Field(default=None, max_length=1_500_000, exclude=True)


class ServicoIn(BaseModel):
    cliente_mei_id: int
    descricao: str = Field(min_length=2, max_length=500)
    data_servico: date | None = None
    cobrado: str = '0,00'
    recebido: str = '0,00'


class TarefaIn(BaseModel):
    cliente_mei_id: int | None = None
    titulo: str = Field(min_length=2, max_length=180)
    descricao: str = Field(default='', max_length=2000)
    prazo: date | None = None
    status: Literal['Pendente', 'Em andamento', 'Aguardando cliente', 'Enviado', 'Concluído'] = 'Pendente'


class AgendamentoIn(BaseModel):
    cliente_mei_id: int | None = None
    data: date
    titulo: str = Field(min_length=2, max_length=180)
    notas: str = Field(default='', max_length=2000)


class ModeloDocumentoIn(BaseModel):
    nome: str = Field(min_length=2, max_length=180)
    texto: str = Field(min_length=2, max_length=50_000)


class AdminEditProfile(BaseModel):
    nome_escritorio: str = Field(min_length=2, max_length=180)
    responsavel: str = Field(min_length=2, max_length=180)
    documento: str
    email: EmailStr

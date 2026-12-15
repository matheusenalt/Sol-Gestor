from datetime import datetime, date, timezone
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.models.database import Base


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Contador(Base):
    __tablename__ = 'contadores'
    id: Mapped[int] = mapped_column(primary_key=True)
    nome_escritorio: Mapped[str] = mapped_column(String(180))
    responsavel: Mapped[str] = mapped_column(String(180))
    documento: Mapped[str] = mapped_column(String(14))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    senha_hash: Mapped[str] = mapped_column(String(250))
    plano_nome: Mapped[str] = mapped_column(String(80), default='Starter 20')
    limite_meis: Mapped[int] = mapped_column(Integer, default=20)
    valor_mensal_centavos: Mapped[int] = mapped_column(Integer, default=0)
    assinatura_expira_em: Mapped[datetime] = mapped_column(DateTime)
    ativo: Mapped[bool] = mapped_column(Boolean, default=False)
    is_superadmin: Mapped[bool] = mapped_column(Boolean, default=False)
    token_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    mfa_totp_secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    mfa_last_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (CheckConstraint('limite_meis >= 0'), CheckConstraint('valor_mensal_centavos >= 0'))


class ClienteMEI(Base):
    __tablename__ = 'clientes_mei'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'), index=True)
    nome: Mapped[str] = mapped_column(String(180))
    tipo_pessoa: Mapped[str] = mapped_column(String(4), default='CNPJ')
    documento: Mapped[str] = mapped_column(String(14))
    razao_social: Mapped[str] = mapped_column(String(200), default='')
    fantasia: Mapped[str] = mapped_column(String(200), default='')
    telefone: Mapped[str] = mapped_column(String(30), default='')
    email: Mapped[str] = mapped_column(String(254), default='')
    honorarios_centavos: Mapped[int] = mapped_column(Integer, default=0)
    abertura_em: Mapped[date | None] = mapped_column(Date, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (
        UniqueConstraint('contador_id', 'documento'),
        UniqueConstraint('contador_id', 'id'),
        CheckConstraint("tipo_pessoa IN ('CNPJ', 'CPF')"),
        CheckConstraint('honorarios_centavos >= 0'),
    )


class Competencia(Base):
    __tablename__ = 'competencias'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'), index=True)
    cliente_mei_id: Mapped[int] = mapped_column(Integer)
    competencia: Mapped[str] = mapped_column(String(7))
    faturamento_centavos: Mapped[int] = mapped_column(Integer, default=0)
    faturamento_importado_centavos: Mapped[int] = mapped_column(Integer, default=0)
    das_enviado: Mapped[bool] = mapped_column(Boolean, default=False)
    das_vencimento: Mapped[date | None] = mapped_column(Date, nullable=True)
    das_pago: Mapped[bool] = mapped_column(Boolean, default=False)
    honorarios_pagos: Mapped[bool] = mapped_column(Boolean, default=False)
    extratos_recebidos: Mapped[bool] = mapped_column(Boolean, default=False)
    comprovante_path: Mapped[str] = mapped_column(Text, default='')
    observacoes: Mapped[str] = mapped_column(Text, default='')
    __table_args__ = (
        ForeignKeyConstraint(['contador_id','cliente_mei_id'], ['clientes_mei.contador_id','clientes_mei.id'], ondelete='CASCADE'),
        UniqueConstraint('contador_id','cliente_mei_id','competencia'),
        CheckConstraint('faturamento_centavos >= 0'),
    )


class Transacao(Base):
    __tablename__ = 'transacoes'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'))
    cliente_mei_id: Mapped[int] = mapped_column(Integer)
    data: Mapped[str] = mapped_column(String(10))
    descricao: Mapped[str] = mapped_column(String(500))
    valor_centavos: Mapped[int] = mapped_column(Integer)
    origem: Mapped[str] = mapped_column(String(10))
    hash_linha: Mapped[str] = mapped_column(String(64))
    revisao_status: Mapped[str] = mapped_column(String(16), nullable=False, default='pendente')
    competencia_confirmada: Mapped[str | None] = mapped_column(String(7), nullable=True)
    __table_args__ = (
        Index('ix_transacoes_contador_cliente', 'contador_id', 'cliente_mei_id'),
        ForeignKeyConstraint(['contador_id','cliente_mei_id'], ['clientes_mei.contador_id','clientes_mei.id'], ondelete='CASCADE'),
        UniqueConstraint('contador_id','cliente_mei_id','hash_linha'),
    )


class Documento(Base):
    __tablename__ = 'documentos'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'))
    cliente_mei_id: Mapped[int] = mapped_column(Integer)
    tipo: Mapped[str] = mapped_column(String(30))
    nome_arquivo: Mapped[str] = mapped_column(String(180))
    storage_path: Mapped[str] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (
        Index('ix_documentos_contador_cliente', 'contador_id', 'cliente_mei_id'),ForeignKeyConstraint(['contador_id','cliente_mei_id'], ['clientes_mei.contador_id','clientes_mei.id'], ondelete='CASCADE'),)


class CertificadoA1(Base):
    __tablename__ = 'certificados_a1'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'))
    cliente_mei_id: Mapped[int] = mapped_column(Integer)
    storage_path: Mapped[str] = mapped_column(Text)
    nome_arquivo: Mapped[str] = mapped_column(String(180))
    expira_em: Mapped[datetime] = mapped_column(DateTime)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (
        Index('ix_certificados_a1_contador_cliente', 'contador_id', 'cliente_mei_id'),ForeignKeyConstraint(['contador_id','cliente_mei_id'], ['clientes_mei.contador_id','clientes_mei.id'], ondelete='CASCADE'),)


class Obrigacao(Base):
    __tablename__ = 'obrigacoes'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'))
    cliente_mei_id: Mapped[int] = mapped_column(Integer)
    titulo: Mapped[str] = mapped_column(String(180))
    vence_em: Mapped[date] = mapped_column(Date)
    __table_args__ = (
        Index('ix_obrigacoes_contador_cliente', 'contador_id', 'cliente_mei_id'),ForeignKeyConstraint(['contador_id','cliente_mei_id'], ['clientes_mei.contador_id','clientes_mei.id'], ondelete='CASCADE'),)


class NotaEmitida(Base):
    __tablename__ = 'notas_emitidas'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'))
    cliente_mei_id: Mapped[int] = mapped_column(Integer)
    provedor: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30))
    identificador_externo: Mapped[str] = mapped_column(String(150), default='')
    chave_acesso: Mapped[str | None] = mapped_column(String(80), nullable=True)
    competencia: Mapped[str | None] = mapped_column(String(7), nullable=True)
    valor_centavos: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    xml_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    origem: Mapped[str] = mapped_column(String(20), nullable=False, default='emissao')
    revisao_status: Mapped[str] = mapped_column(String(16), nullable=False, default='pendente')
    competencia_confirmada: Mapped[str | None] = mapped_column(String(7), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (
        Index('ix_notas_emitidas_contador_cliente', 'contador_id', 'cliente_mei_id'),
        UniqueConstraint('contador_id', 'cliente_mei_id', 'chave_acesso', name='uq_nota_chave_tenant'),
        UniqueConstraint('contador_id', 'cliente_mei_id', 'idempotency_key', name='uq_nota_idempotencia_tenant'),
        CheckConstraint('valor_centavos >= 0', name='ck_nota_valor_positivo'),
        CheckConstraint("origem IN ('adn','emissao','xml')", name='ck_nota_origem'),
        ForeignKeyConstraint(['contador_id','cliente_mei_id'], ['clientes_mei.contador_id','clientes_mei.id'], ondelete='CASCADE'),)


class Servico(Base):
    __tablename__ = 'servicos'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'))
    cliente_mei_id: Mapped[int] = mapped_column(Integer)
    descricao: Mapped[str] = mapped_column(String(500))
    data_servico: Mapped[date | None] = mapped_column(Date)
    cobrado_centavos: Mapped[int] = mapped_column(Integer, default=0)
    recebido_centavos: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (
        Index('ix_servicos_contador_cliente', 'contador_id', 'cliente_mei_id'),
        ForeignKeyConstraint(['contador_id','cliente_mei_id'], ['clientes_mei.contador_id','clientes_mei.id'], ondelete='CASCADE'),
        CheckConstraint('cobrado_centavos >= 0'), CheckConstraint('recebido_centavos >= 0'),
        CheckConstraint('recebido_centavos <= cobrado_centavos'),
    )


class Tarefa(Base):
    __tablename__ = 'tarefas'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'))
    cliente_mei_id: Mapped[int | None] = mapped_column(Integer)
    titulo: Mapped[str] = mapped_column(String(180))
    descricao: Mapped[str] = mapped_column(Text, default='')
    prazo: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(40), default='Pendente')
    __table_args__ = (
        Index('ix_tarefas_contador_cliente', 'contador_id', 'cliente_mei_id'),ForeignKeyConstraint(['contador_id','cliente_mei_id'], ['clientes_mei.contador_id','clientes_mei.id'], ondelete='CASCADE'),)


class Agendamento(Base):
    __tablename__ = 'agendamentos'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'))
    cliente_mei_id: Mapped[int | None] = mapped_column(Integer)
    data: Mapped[date] = mapped_column(Date)
    titulo: Mapped[str] = mapped_column(String(180))
    notas: Mapped[str] = mapped_column(Text, default='')
    __table_args__ = (
        Index('ix_agendamentos_contador_cliente', 'contador_id', 'cliente_mei_id'),ForeignKeyConstraint(['contador_id','cliente_mei_id'], ['clientes_mei.contador_id','clientes_mei.id'], ondelete='CASCADE'),)


class ModeloDocumento(Base):
    __tablename__ = 'modelos_documento'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'))
    nome: Mapped[str] = mapped_column(String(180))
    texto: Mapped[str] = mapped_column(Text)
    __table_args__ = (UniqueConstraint('contador_id', 'nome'),)


class ImportacaoLegado(Base):
    __tablename__ = 'importacoes_legado'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'))
    arquivo_sha256: Mapped[str] = mapped_column(String(64))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint('contador_id','arquivo_sha256'),)


class Auditoria(Base):
    __tablename__ = 'auditoria'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int | None] = mapped_column(ForeignKey('contadores.id', ondelete='SET NULL'), index=True, nullable=True)
    ator: Mapped[str] = mapped_column(String(150))
    acao: Mapped[str] = mapped_column(String(100))
    entidade: Mapped[str] = mapped_column(String(100), default='')
    ip: Mapped[str] = mapped_column(String(64), default='')
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PasswordReset(Base):
    __tablename__ = 'password_resets'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expira_em: Mapped[datetime] = mapped_column(DateTime)
    usado_em: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MfaRecoveryCode(Base):
    __tablename__ = 'mfa_recovery_codes'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    __table_args__ = (UniqueConstraint('contador_id', 'code_hash'),)


class Consentimento(Base):
    __tablename__ = 'consentimentos'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'), index=True)
    proposito: Mapped[str] = mapped_column(String(120))
    versao_politica: Mapped[str] = mapped_column(String(32))
    registrado_em: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CertificadoEscritorio(Base):
    __tablename__ = 'certificados_escritorio'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'), index=True)
    nome_arquivo: Mapped[str] = mapped_column(String(180))
    storage_path: Mapped[str] = mapped_column(Text)
    expira_em: Mapped[datetime] = mapped_column(DateTime)
    titular_documento: Mapped[str] = mapped_column(String(14))
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ProcuracaoEletronica(Base):
    __tablename__ = 'procuracoes_eletronicas'
    id: Mapped[int] = mapped_column(primary_key=True)
    contador_id: Mapped[int] = mapped_column(ForeignKey('contadores.id', ondelete='CASCADE'), index=True)
    cliente_mei_id: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default='nao_declarada')
    declarada_em: Mapped[date | None] = mapped_column(Date, nullable=True)
    observacao: Mapped[str] = mapped_column(Text, default='')
    __table_args__ = (
        ForeignKeyConstraint(['contador_id', 'cliente_mei_id'], ['clientes_mei.contador_id', 'clientes_mei.id'], ondelete='CASCADE'),
        UniqueConstraint('contador_id', 'cliente_mei_id', name='uq_procuracao_tenant_cliente'),
        CheckConstraint("status IN ('declarada','nao_declarada')", name='ck_procuracao_status'),
    )

from functools import lru_cache
from pathlib import Path
from pydantic import Field, SecretStr, field_validator, model_validator
from urllib.parse import urlsplit
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')

    demo_mode: bool = True
    docs_enabled: bool = False
    smtp_host: str = ''
    smtp_port: int = 587
    smtp_username: str = ''
    smtp_password: SecretStr = SecretStr('')
    smtp_sender: str = ''
    smtp_starttls: bool = True
    password_reset_minutes: int = Field(default=30, ge=5, le=120)
    app_name: str = 'Sol MEI SaaS'
    database_url: str = 'sqlite:///./data/saas.sqlite3'
    jwt_secret: SecretStr = Field(min_length=32)
    master_key: SecretStr
    cookie_secure: bool = True
    session_hours: int = Field(default=8, ge=1, le=168)
    storage_dir: Path = Path('./data/private')
    public_base_url: str = 'http://localhost:8000'
    whatsapp_comercial: str = ''
    mei_alert_excess_pct: int = Field(default=20, ge=0, le=100)
    mei_limit_2026_centavos: int = 8_100_000
    mei_limit_2027_centavos: int | None = None
    mei_limit_2028_centavos: int | None = None
    mei_future_limit_source: str = ''
    audit_retention_days: int = Field(default=365, ge=30, le=3650)
    redis_rate_limit_url: SecretStr = SecretStr('')
    public_cache_ttl_sec: int = Field(default=180, ge=0, le=3600)
    public_cache_max_entries: int = Field(default=512, ge=10, le=10000)
    retention_days: int | None = Field(default=None, ge=30, le=36500)
    max_cpf_clients: int = Field(default=500, ge=0, le=1_000_000)
    allowed_hosts: str = ''
    forwarded_allow_ips: str = '127.0.0.1'
    pro_100_preco_centavos: int | None = Field(default=None, ge=0)
    require_mfa_superadmin: bool = False
    max_upload_bytes: int = Field(default=10_000_000, gt=0)
    nfse_ambiente: str = 'producao_restrita'
    nfse_emissao_habilitada: bool = False
    nfse_adn_habilitado: bool = False
    nfse_representacao_homologada: bool = False
    nfse_xsd_path: str = ''
    nfse_dps_request_field: str = ''
    nfe_habilitada: bool = False
    nfe_provider: str = ''
    nfe_ambiente: str = 'homologacao'
    nfe_token: SecretStr = SecretStr('')

    @field_validator('public_base_url')
    @classmethod
    def validate_base_url(cls, value: str):
        parsed = urlsplit(value)
        if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {'', '/'}:
            raise ValueError('PUBLIC_BASE_URL deve ser origem HTTP(S) sem caminho ou credenciais')
        return value.rstrip('/')

    @field_validator('master_key')
    @classmethod
    def validate_key(cls, value: SecretStr):
        from base64 import urlsafe_b64decode
        try:
            key = urlsafe_b64decode(value.get_secret_value())
        except Exception as exc:
            raise ValueError('MASTER_KEY deve ser base64 URL-safe') from exc
        if len(key) != 32:
            raise ValueError('MASTER_KEY deve conter 32 bytes codificados em base64')
        return value

    @model_validator(mode='after')
    def isolate_demo(self):
        if self.demo_mode:
            host = urlsplit(self.public_base_url).hostname
            if host not in {'localhost', '127.0.0.1', '::1'} or self.allowed_hosts:
                raise ValueError('A edição demonstrativa exige uma origem local.')
            if not self.database_url.startswith('sqlite:///'):
                raise ValueError('A edição demonstrativa usa somente SQLite local.')
            if any((self.smtp_host, self.nfe_habilitada, self.nfse_emissao_habilitada,
                    self.nfse_adn_habilitado, self.redis_rate_limit_url.get_secret_value(),
                    self.whatsapp_comercial)):
                raise ValueError('Integrações externas ficam desativadas na edição demonstrativa.')
        return self

    def key_bytes(self):
        from base64 import urlsafe_b64decode
        return urlsafe_b64decode(self.master_key.get_secret_value())

    def mei_limit_for(self, year: int):
        if year <= 2026:
            return self.mei_limit_2026_centavos
        value = {2027: self.mei_limit_2027_centavos, 2028: self.mei_limit_2028_centavos}.get(year)
        if value is None or not self.mei_future_limit_source:
            raise ValueError('Teto futuro requer valor por ano e fonte em MEI_FUTURE_LIMIT_SOURCE')
        return value


@lru_cache

def get_settings() -> Settings:
    return Settings()

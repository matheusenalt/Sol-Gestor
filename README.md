# Sol Gestor

Demonstração local de rotinas de um escritório contábil. Inclui autenticação, separação por organização, registro e revisão de dados fictícios, relatórios e migrações com SQLite. Os valores e planos da demonstração são fictícios. A edição não processa pagamentos.

## Instalação local

Use Python 3.12 e Node.js 22.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
npm ci --ignore-scripts
npm run build:css
npm run vendor:alpine
cp .env.example .env
```

Preencha as chaves no arquivo local. Cada comando imprime um valor distinto:

```sh
python -c 'import secrets; print(secrets.token_urlsafe(32))'
python -c 'from base64 import urlsafe_b64encode; import secrets; print(urlsafe_b64encode(secrets.token_bytes(32)).decode())'
```

O primeiro valor é `JWT_SECRET` e o segundo, `MASTER_KEY`. Use somente dados fictícios e preserve o arquivo `.env` fora do Git.

```sh
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
python -m pytest -q
```

Abra [127.0.0.1:8000](http://127.0.0.1:8000). Abra **Cadastro** para criar uma conta de laboratório. A aplicação mantém login, proteção de sessão e isolamento entre contas. A configuração de demonstração exige SQLite e origem de loopback, desativa emissão/consulta fiscal externa e recusa um servidor de e-mail ou Redis. O modo fora da demonstração fica reservado a ambientes controlados com configuração e homologação próprias. As integrações dos testes usam mocks e bancos descartáveis.

## Organização

- `app/core/` configura sessão, autenticação e ambiente.
- `app/models/` e `alembic/` definem persistência e migrações.
- `app/routers/` e `app/templates/` implementam a API e a interface.
- `tests/` cobre autenticação, segregação, importação, privacidade e o modo de demonstração.

Fonte fornecida por Matheus Sena. O snapshot não declara licença de reutilização geral para o código autoral. Alpine CSP e Tailwind mantêm suas licenças MIT. Consulte as dependências instaladas para as licenças dos demais componentes. Esta demonstração técnica não fornece aconselhamento fiscal.

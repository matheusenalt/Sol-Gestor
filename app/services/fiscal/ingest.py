from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.entities import NotaEmitida


def registrar_nota(db: Session, *, contador_id: int, cliente_id: int, chave_acesso: str,
                   competencia: str, valor_centavos: int, origem: str, status: str) -> tuple[NotaEmitida, bool]:
    if not chave_acesso or not chave_acesso.isdigit() or not 40 <= len(chave_acesso) <= 60:
        raise ValueError('Chave fiscal inválida')
    if origem not in {'adn', 'emissao', 'xml'}:
        raise ValueError('Origem inválida')
    if type(valor_centavos) is not int or valor_centavos < 0:
        raise ValueError('Valor deve ser inteiro em centavos')
    if len(competencia) != 7 or competencia[4] != '-' or not competencia[:4].isdigit() or competencia[5:] not in {f'{m:02}' for m in range(1, 13)}:
        raise ValueError('Competência inválida')
    previous = db.scalar(select(NotaEmitida).where(NotaEmitida.contador_id == contador_id,
        NotaEmitida.cliente_mei_id == cliente_id, NotaEmitida.chave_acesso == chave_acesso))
    if previous:
        return previous, False
    # A origem e status permanecem pendentes até revisão do contador e confirmação fiscal.
    nota = NotaEmitida(contador_id=contador_id, cliente_mei_id=cliente_id, chave_acesso=chave_acesso,
        competencia=competencia, valor_centavos=valor_centavos, origem=origem,
        provedor='nfse_nacional' if origem == 'adn' else 'importacao_xml', status=status,
        revisao_status='pendente')
    db.add(nota)
    db.flush()
    return nota, True

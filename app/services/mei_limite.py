from app.core.config import get_settings


# Base vigente para 2026 e proporcionalidade no ano de abertura:
# https://www8.receita.fazenda.gov.br/SimplesNacional/Arquivos/manual/MANUAL_DESENQUADRAMENTO_SIMEI.pdf
# Alterações futuras: LC 238/2026 https://legis.senado.gov.br/norma/44276013/publicacao/44280206
# Valores futuros exigem ativação explícita em Settings para evitar pressupostos no SaaS.
def avaliar_teto(cliente, faturamento_anual_centavos: int, ano: int) -> dict:
    resposta = {'faixa': 'normal', 'aviso': 'Confirmar com contador',
                'faturamento_anual_centavos': faturamento_anual_centavos,
                'limite_referencia_centavos': None, 'percent': None,
                'alerta_80_por_cento': False}
    if getattr(cliente, 'tipo_pessoa', None) != 'CNPJ':
        resposta['faixa'] = 'nao_aplicavel'
        return resposta
    try:
        limite = get_settings().mei_limit_for(ano)
    except ValueError:
        resposta.update(faixa='sem_parametro', aviso='Teto do ano não configurado. Confirmar com contador')
        return resposta
    abertura = getattr(cliente, 'abertura_em', None)
    if abertura is not None and abertura.year == ano:
        # A fração de mês de abertura é considerada mês completo (Receita Federal).
        limite = (limite * (13 - abertura.month)) // 12
    if limite <= 0:
        resposta.update(faixa='sem_parametro', aviso='Teto inválido. Confirmar com contador')
        return resposta
    percentual = (faturamento_anual_centavos * 100) // limite
    excesso = 100 + get_settings().mei_alert_excess_pct
    if faturamento_anual_centavos * 100 > limite * excesso:
        faixa = 'excesso'
    elif faturamento_anual_centavos >= limite:
        faixa = 'acima_100'
    elif faturamento_anual_centavos * 100 >= limite * 80:
        faixa = 'atencao_80'
    else:
        faixa = 'normal'
    resposta.update(faixa=faixa, limite_referencia_centavos=limite, percent=percentual,
                    alerta_80_por_cento=faixa in ('atencao_80', 'acima_100', 'excesso'))
    return resposta

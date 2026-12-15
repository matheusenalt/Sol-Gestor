import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def to_centavos(value: str | Decimal | int) -> int:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError('Informe dinheiro como texto ou Decimal, nunca float')
    if isinstance(value, int):
        return value * 100
    raw = str(value).strip().replace('R$', '').replace('\u00a0', '').replace(' ', '')
    if not raw or not re.fullmatch(r'-?[\d.,]+', raw):
        raise ValueError('Valor monetário inválido')
    sign = '-' if raw.startswith('-') else ''
    raw = raw.lstrip('-')
    if ',' in raw:
        if raw.count(',') != 1 or not re.fullmatch(r'\d{1,3}(\.\d{3})+|\d+', raw.split(',')[0]):
            raise ValueError('Separador monetário inválido')
        left, right = raw.split(',')
        if len(right) not in (1, 2):
            raise ValueError('Use no máximo duas casas decimais')
        raw = left.replace('.', '') + '.' + right
    else:
        if raw.count('.') > 1 or not re.fullmatch(r'\d+(\.\d{1,2})?', raw):
            raise ValueError('Formato monetário inválido; para milhar use 1.234,56')
    try:
        cents = Decimal(sign + raw) * 100
        if not cents.is_finite() or cents != cents.to_integral_value(rounding=ROUND_HALF_UP):
            raise ValueError('Use no máximo duas casas decimais')
        result = int(cents)
        if abs(result) > 9_000_000_000_000_000:
            raise ValueError('Valor monetário excede o limite permitido')
        return result
    except (InvalidOperation, OverflowError) as exc:
        raise ValueError('Valor monetário inválido') from exc


def from_centavos(value: int) -> str:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError('O valor em centavos deve ser inteiro')
    sign = '-' if value < 0 else ''
    n = abs(value)
    return f'{sign}{n // 100},{n % 100:02d}'


def reais(value: int) -> str:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError('O valor em centavos deve ser inteiro')
    sign = '-' if value < 0 else ''
    n = abs(value)
    integer = f'{n // 100:,}'.replace(',', '.')
    return f'{sign}R$ {integer},{n % 100:02d}'

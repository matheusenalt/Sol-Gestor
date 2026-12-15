import pytest
from app.core.money import to_centavos, from_centavos, reais


@pytest.mark.parametrize('value,expected',[('R$ 1.234,56',123456),('0,01',1),('120.90',12090),('1',100),(-1,-100),('0,00',0)])
def test_money_conversions(value,expected):
    assert to_centavos(value)==expected
    assert to_centavos(from_centavos(expected))==expected


def test_money_rejects_floats_and_bad_decimals():
    for v in ('1,234','1.234.56',float('nan'),'1abc','', '1e20'):
        with pytest.raises(ValueError): to_centavos(v)
    assert reais(123456) == 'R$ 1.234,56'

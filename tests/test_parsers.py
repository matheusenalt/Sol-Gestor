from app.services.parsers import parse_nfe_xml, parse_statement


def test_nfexml_legacy_example():
    from pathlib import Path
    path = Path(__file__).resolve().parent/'fixtures'/'nota-fiscal-exemplo.xml'
    nfe=parse_nfe_xml(path.read_bytes())
    assert nfe['numero']=='123' and nfe['valor_centavos']==14990


def test_csv_and_ofx_examples():
    from pathlib import Path
    base=Path(__file__).resolve().parent/'fixtures'
    assert len(parse_statement((base/'extrato-demo.csv').read_bytes(),'csv'))>=1
    assert len(parse_statement((base/'extrato-demo.ofx').read_bytes(),'ofx'))>=1

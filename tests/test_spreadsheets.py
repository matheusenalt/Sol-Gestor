from io import BytesIO
from openpyxl import load_workbook


def test_xlsx_template_and_import(client,login):
    headers=login('a')
    template=client.get('/api/v1/clientes/modelo-planilha',headers=headers)
    assert template.status_code==200
    workbook=load_workbook(BytesIO(template.content))
    worksheet=workbook.active
    assert worksheet['A1'].value=='nome'
    worksheet.append(['Fulano','CNPJ','99011002999914','','','','','90,00',''])
    worksheet.append(['Invalido','CNPJ','123','','','','','70,00',''])
    buf=BytesIO();workbook.save(buf)
    response=client.post('/api/v1/clientes/importar-planilha',files={'arquivo':('clientes.xlsx',buf.getvalue())},headers=headers)
    assert response.status_code==200,response.text
    outcome=response.json()
    assert outcome['importados']==2 and outcome['erros'][0]['linha']==4
    assert client.post('/api/v1/clientes/importar-planilha',files={'arquivo':('clientes.xlsx',buf.getvalue())},headers=headers).json()['importados']==0


def test_plan_exceeded_is_atomic(client,login):
    h=login('a')
    model=client.get('/api/v1/clientes/modelo-planilha?formato=csv',headers=h).content.decode('utf-8-sig')
    model += 'Outro;CNPJ;99011002999914;;;;;75,00;\n'
    model += 'Terceiro;CNPJ;99011004999903;;;;;75,00;\n'
    response=client.post('/api/v1/clientes/importar-planilha',files={'arquivo':('clientes.csv',model.encode())},headers=h)
    assert response.status_code==200,response.text
    assert response.json()['limite_excedido'] is True
    assert client.get('/api/v1/clientes',headers=h).json()==[]

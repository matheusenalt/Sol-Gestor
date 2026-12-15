from app.models.database import SessionLocal
from app.models.entities import Consentimento, Contador


def test_registration_maintains_explicit_opt_in_record(client):
    body={'nome_escritorio':'Escritório Renovado','responsavel':'Paulo Gestor',
          'documento':'99011001999970','email':'gestor-aceite@example.com',
          'senha':'SenhaForte123456!','plano_nome':'Starter 20'}
    response=client.post('/auth/cadastro',json=body)
    assert response.status_code==202,response.text
    approved={**body,'email':'gestor-com-opt-in@example.com','consentimento_privacidade':True}
    response=client.post('/auth/cadastro',json=approved)
    assert response.status_code==202,response.text
    with SessionLocal() as db:
        without=db.query(Contador).filter_by(email=body['email']).one()
        account=db.query(Contador).filter_by(email=approved['email']).one()
        assert db.query(Consentimento).filter_by(contador_id=without.id).count()==0
        record=db.query(Consentimento).filter_by(contador_id=account.id).one()
        assert record.versao_politica=='aviso-v1-2026-11' and record.registrado_em is not None
    assert 'aviso de privacidade' in client.get('/cadastro').text
    assert 'Aviso básico de privacidade' in client.get('/privacidade').text

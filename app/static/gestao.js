const gestãoTypes=['servicos','tarefas','agendamentos','modelos-documento'];
const gestãoRows={};
function gestãoFields(type,row){
  if(type==='servicos')return {descricao:row.descricao,data_servico:row.data_servico||'',cobrado:(row.cobrado_centavos/100).toFixed(2).replace('.',','),recebido:(row.recebido_centavos/100).toFixed(2).replace('.',',')};
  if(type==='tarefas')return {titulo:row.titulo,descricao:row.descricao||'',prazo:row.prazo||'',status:row.status};
  if(type==='agendamentos')return {titulo:row.titulo,data:row.data,notas:row.notas||''};
  return {nome:row.nome,texto:row.texto};
}
function gestãoTitle(type,item){
  return item.descricao||item.titulo||item.nome||'Registro';
}
async function loadGestão(type){
  const target=document.getElementById('lista-'+type);if(!target)return;
  target.replaceChildren();
  try{const rows=await api('/api/v1/gestao/'+type);gestãoRows[type]=rows;
    if(!rows.length)target.append(make('p','Nenhum registro cadastrado.'));
    for(const item of rows){const line=make('div','',{class:'record-line'});line.append(make('strong',gestãoTitle(type,item)));
      const actions=make('div','',{class:'actions'});
      actions.append(button('Editar',()=>{
        const form=document.getElementById('gestao-'+type);form.dataset.editId=item.id;form.dataset.linkedClientId=item.cliente_mei_id??'';
        for(const [key,value] of Object.entries(gestãoFields(type,item))){const el=form.elements.namedItem(key);if(el)el.value=value}
        form.closest('details').open=true;form.scrollIntoView({behavior:'smooth',block:'center'});
      }));
      actions.append(button('Excluir',async()=>{if(!await solConfirm('Excluir este registro?'))return;
        try{await api(`/api/v1/gestao/${type}/${item.id}`,'DELETE');report('Registro excluído.');loadGestão(type)}catch(err){report(err.message,'resultado','error')}
      }));
      if(type==='modelos-documento')actions.append(button('Gerar PDF',()=>{
        if(!activeClient){report('Selecione um cliente antes de gerar o documento.','resultado','error');return}
        window.open(`/api/v1/gestao/modelos-documento/${item.id}/pdf?cliente_mei_id=${activeClient}`,'_blank','noopener,noreferrer');
      }));
      line.append(actions);target.append(line);
    }
  }catch(err){report(err.message,'resultado','error')}
}
for(const type of gestãoTypes){
  const form=document.getElementById('gestao-'+type);if(!form)continue;
  form.addEventListener('submit',async e=>{
    e.preventDefault();const body=Object.fromEntries(new FormData(form));
    if(type!=='modelos-documento')body.cliente_mei_id=form.dataset.editId?(form.dataset.linkedClientId?Number(form.dataset.linkedClientId):null):(activeClient||null);
    if(type==='servicos'&&!body.cliente_mei_id){report('Selecione um cliente para vincular este serviço.','resultado','error');return}
    if(type==='tarefas'&&!body.prazo)body.prazo=null;
    if(type==='servicos'&&!body.data_servico)body.data_servico=null;
    if(type==='agendamentos'&&!body.data)body.data=null;
    const id=form.dataset.editId;
    try{await api('/api/v1/gestao/'+type+(id?'/'+id:''),id?'PUT':'POST',body);
      report('Registro salvo com sucesso.');form.reset();delete form.dataset.editId;delete form.dataset.linkedClientId;loadGestão(type);
    }catch(err){report(err.message,'resultado','error')}
  });
  loadGestão(type);
}

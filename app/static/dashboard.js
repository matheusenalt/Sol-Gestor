let activeClient=null;
function filterClients(v){const s=v.toLowerCase();document.querySelectorAll('#tabelaClientes tbody tr').forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(s))}

function selectClient(id,name){activeClient=id;document.getElementById('selected').textContent=name;document.getElementById('clientid').textContent=id}
const bind=(id, url, mode='POST')=>{document.getElementById(id).onsubmit=async e=>{e.preventDefault();try{
if(!activeClient&&id!=='importar'&&id!=='newclient')throw Error('Selecione primeiro um cliente');
const f=new FormData(e.target), value=typeof url==='function'?url(f):url;
if(id==='newclient'){const obj=Object.fromEntries(f);report(await api(value,mode,obj));location.reload();}
else if(id==='obrigacao'){report(await api(value+'?'+new URLSearchParams({cliente_mei_id:activeClient,titulo:f.get('titulo'),vence_em:f.get('vence_em')}),'POST'));await loadObligations()}
else {report(await api(value,'POST',f));
  if(id==='pfx')e.target.querySelector('[name="senha_pfx"]').value='';
  if(id==='receipt')await loadHistory();
  if(id==='xml')await loadDocuments();
  if(id==='extrato')await loadTransactions();
}
}catch(err){report(err)}}};
bind('newclient','/api/v1/clientes');bind('importar','/api/v1/clientes/importar-planilha');

document.getElementById('monthly').onsubmit=async e=>{e.preventDefault();try{if(!activeClient)throw Error('Selecione um cliente');const f=new FormData(e.target),v={competencia:f.get('competencia'),faturamento:f.get('faturamento'),das_vencimento:f.get('das_vencimento')||null,observacoes:f.get('observacoes')||''};for(const x of ['das_enviado','das_pago','honorarios_pagos','extratos_recebidos'])v[x]=f.has(x);report(await api('/api/v1/clientes/'+activeClient+'/competencias','PUT',v));await loadHistory()}catch(err){report(err)}};
bind('receipt',f=>'/api/v1/clientes/'+activeClient+'/competencias/'+f.get('periodo')+'/comprovante');
bind('xml',()=>'/api/v1/clientes/'+activeClient+'/importar-xml');bind('extrato',()=>'/api/v1/clientes/'+activeClient+'/importar-extrato');
bind('pfx',()=>'/api/v1/clientes/'+activeClient+'/certificado-a1');bind('obrigacao','/api/v1/obrigacoes');

document.querySelector('#buscaCliente')?.addEventListener('input',e=>filterClients(e.target.value));
document.querySelectorAll('[data-select-client]').forEach(b=>b.addEventListener('click',()=>selectClient(Number(b.dataset.selectClient),b.dataset.clientName)));
document.querySelectorAll('[data-open-tab]').forEach(b=>b.addEventListener('click',()=>document.querySelector('[data-tab="'+b.dataset.openTab+'"]')?.click()));
document.querySelectorAll('[data-tab]').forEach(b=>b.addEventListener('click',()=>showTab(b.dataset.tab,b)));

const centsToBR=(v)=>new Intl.NumberFormat('pt-BR',{style:'currency',currency:'BRL'}).format((v||0)/100).replace(/^R\$\s*/, '');
const amountBR=(v)=>new Intl.NumberFormat('pt-BR',{style:'currency',currency:'BRL'}).format((v||0)/100);
const make=(tag, text='', attrs={})=>{const el=document.createElement(tag);el.textContent=String(text??'');for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);return el};
const button=(text, handler)=>{const b=make('button',text,{type:'button',class:'btn btn-small btn-light'});b.addEventListener('click',handler);return b};

async function loadSelectedClient(){
  if(!activeClient)return;
  await Promise.all([loadHistory(),loadDocuments(),loadTransactions(),loadNotes(),loadProcuracao()]);
}
async function loadHistory(){
  const tbody=document.getElementById('historicoCompetencias');if(!tbody)return;
  tbody.replaceChildren();
  try{
    const rows=await api(`/api/v1/clientes/${activeClient}/competencias`);
    if(!rows.length){tbody.append(make('tr',''));tbody.lastChild.append(make('td','Nenhuma competência cadastrada.',{colspan:11}));return}
    for(const item of rows){
      const tr=document.createElement('tr');tr.dataset.competencia=item.competencia;
      tr.append(make('td',item.competencia));
      const manual=document.createElement('input');manual.value=centsToBR(item.faturamento_centavos);manual.setAttribute('aria-label','Faturamento manual');manual.name='faturamento';
      tr.append(document.createElement('td'));tr.lastChild.append(manual);
      tr.append(make('td',amountBR(item.faturamento_importado_centavos)));
      for(const flag of ['das_enviado','das_pago','honorarios_pagos','extratos_recebidos']){
        const input=document.createElement('input');input.type='checkbox';input.checked=!!item[flag];input.name=flag;input.setAttribute('aria-label',flag.replaceAll('_',' '));
        const td=document.createElement('td');td.append(input);tr.append(td);
      }
      const dt=document.createElement('input');dt.type='date';dt.value=item.das_vencimento||'';dt.name='das_vencimento';dt.setAttribute('aria-label','Vencimento DAS');const dateTd=document.createElement('td');dateTd.append(dt);tr.append(dateTd);
      const obs=document.createElement('textarea');obs.name='observacoes';obs.rows=2;obs.maxLength=2000;obs.value=item.observacoes||'';obs.setAttribute('aria-label','Observações');
      const notesTd=document.createElement('td');notesTd.append(obs);tr.append(notesTd);
      const receiptTd=document.createElement('td');
      if(item.comprovante_url)receiptTd.append(make('a','Baixar PDF/imagem',{href:item.comprovante_url,class:'btn btn-small btn-light'}));
      else receiptTd.textContent='Não anexado';
      tr.append(receiptTd);
      const saveBtn=button('Salvar',async()=>{
        try{const body={competencia:item.competencia,faturamento:manual.value,das_vencimento:dt.value||null,observacoes:obs.value};
          for(const flag of ['das_enviado','das_pago','honorarios_pagos','extratos_recebidos'])body[flag]=tr.querySelector(`[name="${flag}"]`).checked;
          await api(`/api/v1/clientes/${activeClient}/competencias`,'PUT',body);report('Competência atualizada.');loadHistory();
        }catch(err){report(err.message,'resultado','error')}
      });
      const last=document.createElement('td');last.append(saveBtn);tr.append(last);tbody.append(tr);
    }
  }catch(err){report(err.message,'resultado','error')}
}
async function loadDocuments(){
  const list=document.getElementById('listaDocumentos');if(!list)return;list.replaceChildren();
  try{const docs=await api(`/api/v1/clientes/${activeClient}/documentos`);
    if(!docs.length)list.append(make('p','Nenhum documento importado.'));
    for(const doc of docs){const row=make('div','',{class:'record-line'});row.append(make('strong',doc.nome_arquivo));
      const a=make('a','Baixar',{href:doc.download_url,class:'btn btn-small btn-light'});row.append(a);list.append(row)}
  }catch(err){report(err.message,'resultado','error')}
}
async function loadTransactions(){
  const list=document.getElementById('listaTransacoes');if(!list)return;list.replaceChildren();
  try{const transactions=await api(`/api/v1/clientes/${activeClient}/transacoes`);
    if(!transactions.length)list.append(make('p','Nenhuma transação importada.'));
    for(const tx of transactions){const row=make('div','',{class:'record-line'});
      row.append(make('strong',`${tx.data} • ${tx.descricao} • ${amountBR(tx.valor_centavos)}`));
      row.append(make('small',tx.revisao_status==='receita'?`Receita confirmada (${tx.competencia_confirmada})`:tx.revisao_status==='ignorar'?'Ignorada':'Aguardando revisão'));
      const actions=make('div','',{class:'actions'});
      if(tx.valor_centavos>0){actions.append(button('Confirmar como receita',async()=>{
        const competencia=await solPrompt('Competência (AAAA-MM) para confirmar esta receita:',tx.data.substring(0,7));
        if(!competencia)return;
        if(!await solConfirm(`Confirma a inclusão de ${amountBR(tx.valor_centavos)} na competência ${competencia}?`))return;
        try{await api(`/api/v1/clientes/${activeClient}/transacoes/${tx.id}/revisar`,'POST',{decisao:'receita',competencia,confirmar_faturamento:true});report('Receita confirmada pelo usuário.');loadTransactions();loadHistory()}
        catch(err){report(err.message,'resultado','error')}
      }))}
      actions.append(button('Ignorar',async()=>{if(!await solConfirm('Ignorar esta transação? Se estiver confirmada, o valor será retirado do faturamento importado.'))return;
        try{await api(`/api/v1/clientes/${activeClient}/transacoes/${tx.id}/revisar`,'POST',{decisao:'ignorar'});report('Transação ignorada.');loadTransactions();loadHistory()}
        catch(err){report(err.message,'resultado','error')}}));row.append(actions);list.append(row);
    }
  }catch(err){report(err.message,'resultado','error')}
}

const originalSelectClient=selectClient;
selectClient=function(id,name){originalSelectClient(id,name);loadSelectedClient()};

async function openClientEdit(id){
  try{const record=await api(`/api/v1/clientes/${id}`);activeClient=id;
    const panel=document.getElementById('editClientPanel');panel.hidden=false;panel.open=true;
    const form=document.getElementById('editClient');form.dataset.clientId=id;
    for(const key of ['nome','tipo_pessoa','documento','razao_social','fantasia','email','telefone','abertura_em']){
      const input=form.elements.namedItem(key);if(input)input.value=record[key]||'';
    }
    form.elements.namedItem('honorarios').value=centsToBR(record.honorarios_centavos);
    panel.scrollIntoView({block:'center',behavior:'smooth'});
  }catch(err){report(err.message,'resultado','error')}
}
document.querySelectorAll('[data-edit-client]').forEach(b=>b.addEventListener('click',()=>openClientEdit(Number(b.dataset.editClient))));
document.querySelectorAll('[data-delete-client]').forEach(b=>b.addEventListener('click',async()=>{
  if(!await solConfirm('Tem certeza que deseja excluir este cliente e seus documentos? Esta ação não poderá ser desfeita.'))return;
  try{await api(`/api/v1/clientes/${b.dataset.deleteClient}`,'DELETE');report('Cliente excluído.');location.reload()}
  catch(err){report(err.message,'resultado','error')}
}));
document.getElementById('editClient')?.addEventListener('submit',async e=>{
  e.preventDefault();const form=e.currentTarget;const obj=Object.fromEntries(new FormData(form));
  try{await api(`/api/v1/clientes/${form.dataset.clientId}`,'PUT',obj);report('Cliente atualizado.');location.reload()}
  catch(err){report(err.message,'resultado','error')}
});

async function loadObligations(){
  const list=document.getElementById('listaObrigacoes');if(!list)return;list.replaceChildren();
  try{const rows=await api('/api/v1/obrigacoes');if(!rows.length){list.append(make('p','Nenhuma obrigação cadastrada.'));return}
    for(const item of rows){const row=make('div','',{class:'record-line'});row.append(make('strong',`${item.vence_em} — ${item.titulo}`));
      row.append(button('Excluir',async()=>{if(!await solConfirm('Excluir esta obrigação?'))return;
        try{await api(`/api/v1/obrigacoes/${item.id}`,'DELETE');report('Obrigação excluída.');loadObligations()}
        catch(err){report(err.message,'resultado','error')}
      }));list.append(row)}
  }catch(err){report(err.message,'resultado','error')}
}
loadObligations();



// Relatório de importação: erros e duplicidades detalhados por linha, sem JSON cru.
document.getElementById('importar').onsubmit=async event=>{
  event.preventDefault();
  const box=document.getElementById('relatorioImportacao');
  try{
    const result=await api('/api/v1/clientes/importar-planilha','POST',new FormData(event.target));
    box.hidden=false;box.replaceChildren();
    box.append(make('h3','Resultado da importação'));
    box.append(make('p',`${result.importados||0} importado(s), ${(result.duplicados||[]).length} duplicado(s), ${(result.erros||[]).length} erro(s).`));
    if(result.limite_excedido)box.append(make('p','Limite de clientes excedido: nenhuma linha foi importada.',{class:'notice notice-error'}));
    const table=make('table','',{class:'table'}),head=make('thead'),heading=make('tr');
    ['Linha','Situação','Detalhe'].forEach(s=>heading.append(make('th',s)));head.append(heading);table.append(head);
    const body=make('tbody');
    for(const [kind,arr] of [['Duplicado',result.duplicados||[]],['Erro',result.erros||[]]]){
      for(const item of arr){const row=make('tr');
        row.append(make('td',item.linha??'-'));
        row.append(make('td',kind));row.append(make('td',item.motivo||'Verifique a linha'));
        body.append(row)}
    }
    if(!body.children.length){const row=make('tr');row.append(make('td','Nenhuma inconsistência encontrada.',{colspan:'3'}));body.append(row)}
    table.append(body);box.append(table);report(result);
    if(result.importados>0){box.append(make('p','Os clientes importados aparecem após atualizar a página.'))}
  }catch(error){report(error,'resultado','error');box.hidden=false;box.replaceChildren(make('p','Não foi possível importar. Confira o arquivo e tente novamente.'))}
};


async function loadNotes(){
  const list=document.getElementById('listaNotas');if(!list||!activeClient)return;
  list.replaceChildren();
  try{const notas=await api(`/api/v1/clientes/${activeClient}/notas`);
    if(!notas.length)list.append(make('p','Nenhuma nota fiscal registrada.'));
    for(const nota of notas){const row=make('div','',{class:'record-line'});
      row.append(make('strong',`${nota.competencia||'Sem competência'} • ${amountBR(nota.valor_centavos)} • ${nota.status} • ${nota.origem}`));
      row.append(make('small',nota.revisao_status==='receita'?'Receita confirmada':nota.revisao_status==='ignorar'?'Ignorada':'Aguardando revisão'));
      if(['autorizado','emitida','importada_confirmada'].includes(nota.status)){
        row.append(button('Confirmar receita',async()=>{
          const competencia=await solPrompt('Competência da receita (AAAA-MM)',nota.competencia||'');
          if(!competencia||!await solConfirm(`Confirmar ${amountBR(nota.valor_centavos)} como faturamento? Confira se já não consta no extrato.`))return;
          try{await api(`/api/v1/clientes/${activeClient}/notas/${nota.id}/revisar`,'POST',{decisao:'receita',competencia,confirmar_faturamento:true});report('Receita de nota confirmada.');loadNotes();loadHistory()}
          catch(e){report(e,'resultado','error')}
        }));
      }
      row.append(button('Ignorar',async()=>{
        if(!await solConfirm('Ignorar esta nota no faturamento importado?'))return;
        try{await api(`/api/v1/clientes/${activeClient}/notas/${nota.id}/revisar`,'POST',{decisao:'ignorar'});loadNotes();loadHistory();report('Nota ignorada no faturamento.')}
        catch(e){report(e,'resultado','error')}
      }));list.append(row);
    }
  }catch(e){report(e,'resultado','error')}
}

async function loadOfficeCerts(){
  const list=document.getElementById('officeCertList');if(!list)return;
  list.replaceChildren();
  try{const data=await api('/api/v1/escritorio/certificado-a1');
    if(!data.length)list.append(make('p','Nenhum certificado do escritório.'));
    for(const x of data){const row=make('div','',{class:'record-line'});
      row.append(make('strong',`${x.nome_arquivo} • Vence em ${String(x.expira_em).slice(0,10)}`));
      if(x.alerta_30_dias)row.append(make('small','Atenção: vence em até 30 dias.'));
      row.append(button('Excluir A1',async()=>{
        if(!await solConfirm('Excluir o certificado A1 do escritório?'))return;
        try{await api(`/api/v1/escritorio/certificado-a1/${x.id}`,'DELETE');report('Certificado excluído.');loadOfficeCerts()}
        catch(error){report(error,'resultado','error')}
      }));list.append(row)
    }
  }catch(error){report(error,'resultado','error')}
}

document.getElementById('office-a1')?.addEventListener('submit',async event=>{
  event.preventDefault();const form=event.currentTarget;
  try{await api('/api/v1/escritorio/certificado-a1','POST',new FormData(form));
    form.elements.namedItem('senha_pfx').value='';form.elements.namedItem('arquivo').value='';
    report('Certificado A1 do escritório salvo de forma criptografada.');loadOfficeCerts()
  }catch(error){form.elements.namedItem('senha_pfx').value='';report(error,'resultado','error')}
});

async function loadProcuracao(){
  const form=document.getElementById('procuracao');if(!form||!activeClient)return;
  try{const data=await api(`/api/v1/clientes/${activeClient}/procuracao`);
    form.elements.namedItem('status').value=data.status;
    form.elements.namedItem('declarada_em').value=data.declarada_em||'';
    form.elements.namedItem('observacao').value=data.observacao||'';
  }catch(error){report(error,'resultado','error')}
}
document.getElementById('procuracao')?.addEventListener('submit',async event=>{
  event.preventDefault();if(!activeClient){report('Selecione primeiro um cliente.','resultado','error');return}
  const form=event.currentTarget;
  const body={status:form.elements.namedItem('status').value,
    declarada_em:form.elements.namedItem('declarada_em').value||null,
    observacao:form.elements.namedItem('observacao').value};
  try{await api(`/api/v1/clientes/${activeClient}/procuracao`,'PUT',body);
    report('Registro declaratório salvo; não representa autorização oficial.')
  }catch(error){report(error,'resultado','error')}
});
loadOfficeCerts();

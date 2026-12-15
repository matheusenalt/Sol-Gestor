function publicResult(title, rows) {
  const panel = document.getElementById('resultado');
  if (!panel) return;
  panel.replaceChildren();
  const heading = document.createElement('h3');heading.textContent=title;panel.append(heading);
  const list=document.createElement('dl');list.className='public-result';
  for (const [label,value] of rows) {
    const dt=document.createElement('dt');dt.textContent=label;
    const dd=document.createElement('dd');dd.textContent=String(value??'Não informado');
    list.append(dt,dd);
  }
  panel.append(list);panel.hidden=false;
  panel.className='notice notice-success sol-mt18';
  panel.scrollIntoView({behavior:'smooth',block:'nearest'});
}

document.getElementById('cnpj')?.addEventListener('submit',async event=>{
  event.preventDefault();
  const cnpj=new FormData(event.currentTarget).get('cnpj');
  try {
    const result=await api('/api/public/cnpj/'+encodeURIComponent(cnpj));
    const cnae=result.cnae_principal||{};
    publicResult('Consulta de CNPJ',[
      ['Razão social',result.razao_social],['Nome fantasia',result.nome_fantasia],
      ['Situação cadastral',result.situacao_cadastral],['MEI',result.enquadramento_mei],
      ['CNAE principal',[cnae.codigo,cnae.descricao].filter(Boolean).join(' — ')],['Fonte',result.fonte]
    ]);
  } catch(error){report(error,'resultado','error')}
});

document.getElementById('ncm')?.addEventListener('submit',async event=>{
  event.preventDefault();
  const codigo=new FormData(event.currentTarget).get('ncm');
  try {
    const result=await api('/api/public/ncm/'+encodeURIComponent(codigo));
    const items=(result.resultados||[]).slice(0,20);
    publicResult('Consulta NCM',[
      ...items.map(item=>[item.codigo||'NCM',item.descricao||'Sem descrição']),
      ['Orientação',result.orientacao],['Fonte',result.fonte]
    ]);
  } catch(error){report(error,'resultado','error')}
});

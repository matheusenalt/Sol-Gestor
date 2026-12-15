async function save(b){const r=b.closest('tr');const q=s=>r.querySelector(s);try{report(await api('/admin/contadores/'+r.dataset.id+'/plano','PATCH',{
plano_nome:q('.plano').value,limite_meis:Number(q('.limite').value),valor_mensal_reais:q('.mensalidade').value,
assinatura_expira_em:q('.validade').value+':00',ativo:q('.ativo').checked}))}catch(e){report(e,'resultado','error')}}
async function saveProfile(b){const r=b.closest('tr'),q=s=>r.querySelector(s);try{report(await api('/admin/contadores/'+r.dataset.id+'/perfil','PATCH',{
nome_escritorio:q('.escritorio').value,responsavel:q('.responsavel').value,documento:q('.documento').value,email:q('.email').value}))}catch(e){report(e,'resultado','error')}}
document.getElementById('novo').onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{const plan={
plano_nome:f.get('plano_nome'),limite_meis:Number(f.get('limite_meis')),valor_mensal_reais:f.get('valor_mensal_centavos'),
assinatura_expira_em:f.get('assinatura_expira_em')+':00',ativo:f.has('ativo')};
report(await api('/admin/contadores','POST',{
nome_escritorio:f.get('nome_escritorio'),responsavel:f.get('responsavel'),documento:f.get('documento'),email:f.get('email'),senha:f.get('senha'),plano:plan}));
e.target.reset();location.reload()}catch(err){report(err,'resultado','error')}};
async function toggle(b){const r=b.closest('tr'),a=r.querySelector('.ativo');try{await api('/admin/contadores/'+r.dataset.id+'/acesso?ativo='+a.checked,'PATCH');report('Acesso atualizado.')}catch(e){report(e.message,'resultado','error')}}

document.querySelectorAll('[data-admin-action]').forEach(b=>b.addEventListener('click',()=>({save,saveProfile,toggle})[b.dataset.adminAction](b)));

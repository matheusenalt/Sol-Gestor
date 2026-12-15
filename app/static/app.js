const csrf=()=>document.cookie.split('; ').find(x=>x.startsWith('csrf_token='))?.split('=')[1]||'';
function messageFor(data){
  if(typeof data==='string')return data||'Operação concluída.';
  if(!data)return 'Operação concluída.';
  if(data.aviso)return data.aviso;
  if(Object.hasOwn(data,'importados'))return `${data.importados} registro(s) importado(s), ${(data.duplicados||[]).length||0} duplicado(s) e ${(data.erros||[]).length||0} erro(s).`;
  if(data.status==='pendente_de_ativacao')return 'Cadastro recebido para avaliação.';
  if(data.id)return `Registro #${data.id} atualizado com sucesso.`;
  if(Array.isArray(data))return `${data.length} registro(s) consultado(s).`;
  if(data.ok)return 'Operação concluída.';
  return 'Informações carregadas com sucesso.';
}
async function api(url,method='GET',data=null){
  const options={method,credentials:'same-origin',headers:{'X-CSRF-Token':decodeURIComponent(csrf())}};
  if(data instanceof FormData)options.body=data;
  else if(data!==null){options.headers['Content-Type']='application/json';options.body=JSON.stringify(data)}
  const active=document.activeElement;
  const button=active instanceof HTMLButtonElement?active:null;
  if(button){button.disabled=true;button.setAttribute('aria-busy','true')}
  try{
    const res=await fetch(url,options);
    const body=await res.text();let result;
    try{result=JSON.parse(body)}catch{result=body}
    if(!res.ok){
      const detail=result?.detail??result;
      const msg=Array.isArray(detail)?detail.map(x=>x.msg||'Campo inválido').join('; '):typeof detail==='string'?detail:`Não foi possível concluir a operação (HTTP ${res.status}).`;
      throw Error(msg);
    }
    return result;
  }finally{if(button){button.disabled=false;button.removeAttribute('aria-busy')}}
}
function report(data,id='resultado',kind='success'){
  if(data instanceof Error){kind='error';data=data.message}
  const el=document.getElementById(id);
  if(el){el.textContent=messageFor(data);el.hidden=false;el.className='notice '+(kind==='error'?'notice-error':'notice-success')}
  let toast=document.getElementById('toast-sol');
  if(!toast){toast=document.createElement('div');toast.id='toast-sol';toast.setAttribute('role','status');toast.setAttribute('aria-live','polite');document.body.append(toast)}
  toast.textContent=messageFor(data);
  toast.className='toast-sol '+(kind==='error'?'toast-error':'toast-success');
}
async function logout(){try{await api('/auth/logout','POST');location.href='/login'}catch(err){report(err.message,'resultado','error')}}
function showTab(id,button){
  document.querySelectorAll('.tab-pane').forEach(x=>x.hidden=x.id!==id);
  document.querySelectorAll('[role="tab"]').forEach(x=>{let selected=x===button;x.classList.toggle('is-active',selected);x.setAttribute('aria-selected',String(selected));x.tabIndex=selected?0:-1});
}
document.querySelectorAll('[data-logout]').forEach(b=>b.addEventListener('click',logout));

function solDialog(message, options={}){
  return new Promise(resolve=>{
    const active=document.activeElement;
    const dlg=document.createElement('dialog');dlg.className='sol-dialog';dlg.setAttribute('aria-label',options.input?'Informe o valor':'Confirme a operação');
    const content=document.createElement('div');content.className='sol-dialog-content';
    const title=document.createElement('h2');title.textContent=options.input?'Informação necessária':'Confirmar ação';content.append(title);
    const text=document.createElement('p');text.textContent=message;content.append(text);
    let field;
    if(options.input){field=document.createElement('input');field.type='text';field.value=options.defaultValue||'';field.setAttribute('aria-label',message);content.append(field)}
    const form=document.createElement('form');form.method='dialog';form.className='sol-dialog-actions';
    const cancel=document.createElement('button');cancel.type='submit';cancel.value='cancel';cancel.className='btn btn-light';cancel.textContent='Cancelar';
    const ok=document.createElement('button');ok.type='submit';ok.value='ok';ok.className='btn';ok.textContent=options.input?'Continuar':'Confirmar';
    form.append(cancel,ok);content.append(form);dlg.append(content);document.body.append(dlg);
    let finished=false;
    const finish=()=>{if(finished)return;finished=true;
      const result=dlg.returnValue==='ok'?(field?field.value:true):(field?null:false);
      dlg.remove();active?.focus?.();resolve(result)};
    dlg.addEventListener('close',finish,{once:true});
    dlg.showModal();(field||cancel).focus();
  });
}
async function solConfirm(message){return solDialog(message)}
async function solPrompt(message,defaultValue=''){return solDialog(message,{input:true,defaultValue})}

document.querySelectorAll('[role="tablist"]').forEach(list=>list.addEventListener('keydown',event=>{
  if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
  const tabs=[...list.querySelectorAll('[role="tab"]')];if(!tabs.length)return;
  let pos=tabs.indexOf(document.activeElement);if(pos<0)return;
  event.preventDefault();
  if(event.key==='Home')pos=0;
  else if(event.key==='End')pos=tabs.length-1;
  else pos=(pos+(event.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;
  tabs[pos].focus();tabs[pos].click();
}));

const mobileSideToggle=document.getElementById("mobileSideToggle");
mobileSideToggle?.addEventListener("click",()=>{
  if(document.querySelector('script[src="/static/vendor/alpine-csp.min.js"]'))return;
  const nav=document.getElementById("sideNav");if(!nav)return;
  const expanded=mobileSideToggle.getAttribute("aria-expanded")==="true";
  mobileSideToggle.setAttribute("aria-expanded",String(!expanded));
  nav.dataset.mobileOpen=String(!expanded);
});


// Fechamento do menu móvel com Escape e após navegação (fallback sem Alpine).
const sideNav=document.getElementById('sideNav');
if(mobileSideToggle&&sideNav){
  const closeMobile=()=>{
    if(document.querySelector('script[src="/static/vendor/alpine-csp.min.js"]'))return;
    mobileSideToggle.setAttribute('aria-expanded','false');
    sideNav.dataset.mobileOpen='false';
  };
  document.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&mobileSideToggle.getAttribute('aria-expanded')==='true'){
      closeMobile();mobileSideToggle.focus();
    }
  });
  sideNav.querySelectorAll('a').forEach(link=>link.addEventListener('click',closeMobile));
}

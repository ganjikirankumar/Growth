(()=>{
  const form=document.querySelector('.mobile-auth');
  if(!form)return;
  const fields=form.elements;
  if(fields.confirm){
    const validate=()=>fields.confirm.setCustomValidity(fields.confirm.value!==fields.password.value?'Passwords do not match.':'');
    fields.confirm.addEventListener('input',validate);
    fields.password.addEventListener('input',validate);
  }
  if(!fields.mobile)return;
  fields.mobile.addEventListener('input',()=>{
    fields.mobile.value=fields.mobile.value.replace(/^\+91/,'').replace(/[ ()-]/g,'');
  });
  const note=form.querySelector('[data-ref-status]');
  let timer;
  async function check(){
    const code=fields.ref.value.trim();
    if(!code)return;
    const data=new URLSearchParams({ref:code,csrf_token:fields.csrf_token.value});
    try{
      const res=await fetch('/register/referral',{method:'POST',body:data});
      const result=await res.json();
      if(fields.ref.value.trim()!==code)return;
      note.textContent=result.valid?'Referral code accepted.':'Check the referral code or leave it blank.';
      fields.ref.setCustomValidity(result.valid?'':note.textContent);
    }catch{note.textContent='Growth will check the code when you register.'}
  }
  fields.ref.addEventListener('input',()=>{
    clearTimeout(timer);
    fields.ref.setCustomValidity('');
    note.textContent='';
    timer=setTimeout(check,550);
  });
  check();
})();

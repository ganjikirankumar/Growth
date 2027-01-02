(async()=>{
  for(const form of [...document.querySelectorAll('form[data-pending]')].slice(0,3)){
    const body=new FormData(form);
    body.set('poll','yes');
    for(const delay of [1500,5000,12000]){
      await new Promise(resolve=>setTimeout(resolve,delay));
      try{
        const response=await fetch(form.action,{method:'POST',body});
        if(!response.ok)break;
        const result=await response.json();
        if(result.state!=='Awaiting payment'){location.reload();return;}
      }catch{break;}
    }
  }
})();
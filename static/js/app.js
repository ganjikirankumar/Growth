const $=s=>document.querySelector(s),all=s=>[...document.querySelectorAll(s)];
const theme=()=>document.documentElement.classList.toggle("dark",localStorage.theme==="dark");
theme();
$("[data-theme]").onclick=()=>{localStorage.theme=localStorage.theme==="dark"?"light":"dark";theme()};
all("[data-toggle]").forEach(b=>b.onclick=()=>{let e=document.getElementById(b.dataset.toggle);if(e.id==="search"){e.hidden=!e.hidden;if(!e.hidden)e.querySelector("input").focus()}else e.classList.toggle("open")});
all("[data-eye]").forEach(b=>b.onclick=()=>{let e=b.previousElementSibling;e.type=e.type==="password"?"text":"password"});
all("button[data-amount]").forEach(b=>b.onclick=()=>b.form.elements.amount.value=b.dataset.amount);
const statusFilter=$("[data-status]");
if(statusFilter){
 const search=$("[data-filter]");
 const apply=()=>all("[data-status-value]").forEach(el=>el.hidden=!!((statusFilter.value&&el.dataset.statusValue!==statusFilter.value)||!el.textContent.toLowerCase().includes(search.value.toLowerCase())));
 statusFilter.onchange=apply;
 search.addEventListener("input",apply);
 apply();
}
let index=0,slides=all(".slide"),dots=all("[data-slide]");
function slide(i){index=(i+slides.length)%slides.length;slides.forEach((s,j)=>{s.hidden=j!==index;dots[j].classList.toggle("current",j===index)})}
dots.forEach((b,i)=>b.onclick=()=>slide(i));
all("[data-step]").forEach(b=>b.onclick=()=>slide(index+Number(b.dataset.step)));
all("[data-photo]").forEach(b=>b.onclick=()=>$(".mainimg").src=b.dataset.photo);
all("[data-back]").forEach(b=>b.onclick=()=>history.length>1?history.back():location.assign("/"));
all("[data-copy]").forEach(b=>b.onclick=async()=>{try{await navigator.clipboard.writeText(b.dataset.copy);b.textContent="Copied"}catch{prompt("Copy link",b.dataset.copy)}});
if(!statusFilter)all("[data-filter]").forEach(f=>f.oninput=()=>all("[data-record]").forEach(el=>el.hidden=!el.textContent.toLowerCase().includes(f.value.toLowerCase())));
all("form").forEach(f=>f.addEventListener("submit",e=>{if(f.hasAttribute("data-confirm")&&!confirm((e.submitter?.textContent.trim()||"Continue")+"?")){e.preventDefault();return}if(f.dataset.busy){e.preventDefault();return}if(f.method==="post"){f.dataset.busy="1";if(e.submitter)e.submitter.setAttribute("aria-busy","true");if(e.submitter)e.submitter.textContent="Working…"}}));
window.addEventListener("pageshow",e=>{if(e.persisted)location.reload()});
if("serviceWorker" in navigator)navigator.serviceWorker.register("/sw.js");
window.addEventListener("beforeinstallprompt",e=>{e.preventDefault();let b=$("[data-install]");b.hidden=false;b.onclick=async()=>{await e.prompt();b.hidden=true}});
if($("[data-dashboard]"))setInterval(()=>{if(!document.hidden)location.reload()},60000);
if($("#gateway")){
  const button=$("#gateway"), message=$("#checkout-message"), proof=$("#proof");
  async function send(path,fields){
    const res=await fetch("/api/"+path,{method:"POST",credentials:"same-origin",
      headers:{"Content-Type":"application/json","X-CSRFToken":proof.elements.csrf_token.value},
      body:JSON.stringify({transaction_id:button.dataset.tid,...fields})});
    const data=await res.json().catch(()=>({error:"Refresh the page and sign in again."}));
    if(!res.ok||data.error)throw new Error(data.error||"Checkout unavailable.");
    return data;
  }
  button.onclick=async()=>{
    if(button.disabled)return;
    button.disabled=true;
    let verifying=false,failed=false;
    message.textContent="Preparing checkout…";
    try{
      if(!window.Razorpay)throw new Error("Checkout could not load. Check your connection and refresh.");
      const order=await send("create-order",{amount:Number(button.dataset.amount),currency:"INR"});
      proof.elements.check.hidden=false;
      const modal=new Razorpay({key:button.dataset.key,name:"Growth",order_id:order.order_id,
        amount:order.amount,currency:order.currency,...(button.dataset.recharge==="true"?{config:{display:{blocks:{upi:{name:"Pay via UPI",instruments:[{method:"upi"}]}},sequence:["block.upi"],hide:[{method:"upi",flows:["collect"]}],preferences:{show_default_blocks:true}}}}:{}),
        modal:{ondismiss(){
          if(verifying)return;
          if(!failed)message.textContent="Checkout closed. You can reopen this order.";
          button.disabled=false;
        }},
        async handler({razorpay_order_id,razorpay_payment_id,razorpay_signature}){
          verifying=true;
          message.textContent="Confirming payment…";
          try{
            const result=await send("verify-payment",{razorpay_order_id,razorpay_payment_id,razorpay_signature});
            if(!result.success)throw new Error("Payment unconfirmed.");
            location.reload();
          }catch(err){message.textContent=err.message+" Check payment status before trying again."}
        }});
      modal.on("payment.failed",event=>{
        failed=true;
        message.textContent=event.error?.description||"Payment failed. Please check the payment status.";
      });
      message.textContent="";
      modal.open();
    }catch(err){message.textContent=err.message;button.disabled=false}
  };
}
if(window.Chart)all("[data-chart]").forEach(c=>{let rows=JSON.parse(c.dataset.chart);new Chart(c,{type:"bar",data:{labels:rows.map(r=>r.day),datasets:[{label:c.dataset.title,backgroundColor:"#21865d",data:rows.map(r=>r.members??r.revenue/100)}]}})});

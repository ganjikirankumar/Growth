(() => {
  const form = document.getElementById('store-checkout');
  const button = document.getElementById('store-pay');
  const message = document.getElementById('store-message');
  button.onclick = () => {
    button.disabled = true;
    message.textContent = 'Opening Razorpay…';
    const warn = text => { message.textContent = text; };
    try {
      const checkout = new Razorpay({
        key: form.dataset.key, order_id: form.dataset.order, currency: 'INR',
        amount: Number(form.dataset.amount), name: 'Growth',
        handler: result => {
          warn('Verifying with Razorpay…');
          for (const name of ['razorpay_order_id','razorpay_payment_id','razorpay_signature']) {
            const field = document.createElement('input');
            field.type = 'hidden';
            field.name = name;
            field.value = result[name];
            form.appendChild(field);
          }
          form.submit();
        },
        modal: {ondismiss: () => { button.disabled=false; warn('Checkout closed. Check your payment history before trying again.'); }},
        retry: {enabled:false}
      });
      checkout.on('payment.failed', () => warn('Payment failed. If debited, check your payment history before retrying.'));
      checkout.open();
    } catch {
      button.disabled=false;
      warn('Could not open Razorpay. Check your connection and resume from your payment history.');
    }
  };
  if(form.dataset.topup==='yes' && performance.getEntriesByType('navigation')[0]?.type==='navigate')button.click();
})();

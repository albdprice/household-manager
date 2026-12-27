(() => {
  for (const box of document.querySelectorAll('.water-save')) {
    const form=box.closest('form'), fields=form.elements, note=box.querySelector('output');
    const water=fields.water_ml, baseline=fields.water_saved;
    const controls=[...form.querySelectorAll('button')];
    let pending=false;
    form.addEventListener('submit',event=>{if(pending)event.preventDefault()});
    for (const btn of box.querySelectorAll('button[data-ml]')) {
      btn.addEventListener('click',async()=>{
        if(pending)return;
        if(water && (!water.reportValidity() || (water.value===''?'':String(+water.value))!==baseline.value)){
          note.textContent='Save or correct the typed water total before using a shortcut.';
          water.focus();
          return;
        }
        pending=true;
        controls.forEach(b=>b.disabled=true);
        if(water)water.readOnly=true;
        note.textContent='Saving water…';
        try{
          const id=Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join('');
          const body=new URLSearchParams({token:fields.token.value,page:'daily',action:'water',
            date:box.dataset.day,ml:btn.dataset.ml,tap_id:id,today_only:box.dataset.today,
            origin_view:water?'daily':'home'});
          const response=await fetch('/',{method:'POST',body,credentials:'same-origin',cache:'no-store'});
          if(!response.ok)throw Error('No confirmation');
          const result=await response.json();
          if(!Number.isInteger(result.ml))throw Error('Unknown total');
          baseline.value=String(result.ml);
          if(water){
            water.value=baseline.value;
            let ref=fields.record;
            if(!ref){
              ref=document.createElement('input');
              ref.type='hidden';ref.name='record';form.append(ref);
            }
            ref.value=result.record;
            document.querySelector('#checkin h3').textContent='Edit · '+box.dataset.day;
          }
          const formatted=result.ml.toLocaleString('en-CA')+' mL';
          for(const total of document.querySelectorAll('[data-water-total]'))total.textContent=formatted;
          note.textContent='Saved +'+btn.dataset.ml+' mL · '+formatted+' total'+(result.warning?' · '+result.warning:'');
          const recap=document.querySelector('.day-recap');
          if(recap)recap.outerHTML=result.recap;
          const chart=document.querySelector('.habits');
          if(chart && result.trends){
            const period=chart.querySelector('select').value;
            chart.outerHTML=result.trends;
            const selector=document.querySelector('.habits select');
            selector.value=period;
            selector.dispatchEvent(new Event('change'));
          }
          if(water && result.ledger){
            document.getElementById('day-ledger').innerHTML=result.ledger;
          }
        }catch(error){
          note.textContent='Could not confirm the save. Check the saved day before tapping again. Keep any unsaved edits.';
        }finally{
          if(water)water.readOnly=false;
          controls.forEach(b=>b.disabled=false);
          pending=false;
        }
      });
    }
  }
})();

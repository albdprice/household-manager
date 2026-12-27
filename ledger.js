(()=>{
const $=id=>document.getElementById(id),[ledger,limits,cols,caps,month,today]=JSON.parse($('sheetRows').textContent);
const el=(tag,parent,t)=>{const e=document.createElement(tag);if(t)e.textContent=t;parent.append(e);return e};
const dirty=new Map(), search=[];
function change(){ $('count').textContent=dirty.size+' rows changed';$('preview').disabled=!dirty.size;$('changes').value=JSON.stringify([...dirty.values()])}
for(const [data,header,label] of [[ledger,cols,'Ledger'],[limits,caps,'Limits']]){
 const limit=header===caps,panel=$('grid');el('h3',panel,label);
 const wrap=el('div',panel);wrap.className='scroll ledgergrid';
 const table=el('table',wrap),head=el('tr',el('thead',table)),body=el('tbody',table);
 header.slice(0,-2).forEach(t=>el('th',head,t));el('th',head,'Source');
 function add(row,isNew=false){
 const tr=el('tr',body), fresh=row.slice(),locked=row.at(-1)==='Linked';
 search.push([tr,fresh]); for(const [i,v] of row.slice(0,-2).entries()){
 const td=el('td',tr),money=i===row.length-3;
 if(locked|| (limit&&!isNew&&i<2)){td.textContent=v;continue}
 const select=!limit&&i===1;
 const x=el(select?'select':'input',td);
 x.setAttribute('aria-label',header[i]);
 if(select){for(const k of isNew?['Expense','Refund','Income']:['Expense','Refund'])el('option',x,k)}
 else if(i===0)x.type=limit?'month':'date';
 else if(money){x.type='number';x.step='.01';x.min='0'}
 x.value=v;x.oninput=()=>{fresh[i]=x.value;
 const edited=isNew?fresh.slice(limit?1:2,-2).some(Boolean):fresh.some((z,j)=>z!==row[j]);
 if(edited)dirty.set(tr,fresh);else dirty.delete(tr);tr.classList.toggle('changed',edited);change()};
 }
 el('td',tr,locked?'Linked':isNew?'New':'Editable');
 }
 data.forEach(r=>add(r));const b=el('button',panel,limit?'+ Monthly limit':'+ Posted item');b.type='button';
 b.onclick=()=>{add(limit?[month,'','','','']:[today.startsWith(month)?today:'','Expense','','','','','','',''],true);wrap.scrollTop=wrap.scrollHeight;body.lastChild.querySelector('input').focus()};
}
$('lookup').oninput=e=>{for(const [tr,r] of search)tr.hidden=!r.slice(0,-2).join(' ').toLowerCase().includes(e.target.value.toLowerCase())};
$('xlsx').onchange=e=>{const f=e.target.files[0];$('readExcel').disabled=true;$('xls').value='';if(!f)return;
if(f.size>4000000){alert('Choose a Household workbook under 4 MB.');return}
const reader=new FileReader();reader.onload=()=>{if(f===e.target.files[0]){$('xls').value=reader.result.split(',')[1];$('readExcel').disabled=false}};reader.readAsDataURL(f)};
change();
})()

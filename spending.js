(() => {
'use strict';
const info=JSON.parse(document.getElementById('expense-data').textContent);
const cad=n=>n==null?'—':(n/100).toLocaleString('en-CA',{style:'currency',currency:'CAD'});
const signed=n=>n==null?'—':(n>0?'+':'')+cad(n);
const monthName=(k,year=true)=>new Date(k+'-01T12:00:00').toLocaleDateString('en-CA',year?{month:'short',year:'numeric'}:{month:'short'});
function offset(k,n){
  let [y,m]=k.split('-').map(Number), i=y*12+m-1+n;
  return String(Math.floor(i/12)).padStart(4,'0')+'-'+String(i%12+1).padStart(2,'0');
}
const closed=new Set(info.closed);
const categories=[...new Set(info.rows.map(r=>r[1]))].sort();
function series(end,count,cat='',sub=''){
  // Every bar uses the same day cutoff for a month in progress.
  const current=end===info.current;
  const cutoff=current?info.day:31;
  const sums=new Map();
  for(const [date,c,s,amount] of info.rows){
    if((cat && c!==cat) || (sub && sub!==s) || +date.slice(-2)>cutoff)continue;
    let k=date.slice(0,7);
    sums.set(k,(sums.get(k)||0)+amount);
  }
  let points=[];
  for(let i=1-count-2;i<=0;i++){
    const k=offset(end,i);
    const amount=sums.get(k)??(closed.has(k)?0:null);
    const last3=[...points.slice(-2).map(x=>x.amount),amount];
    const avg=last3.length===3 && last3.every(n=>n!=null)?Math.round(last3.reduce((s,n)=>s+n,0)/3):null;
    points.push({k,amount,avg,closed:closed.has(k)});
  }
  return points.slice(2);
}
function stats(points){
  const end=points[points.length-1], last=points[points.length-2], a=end.amount,b=last.amount;
  const delta=a==null || b==null?null:a-b;
  const pct=delta!=null && b>0?100*delta/b:null;
  const prev=points.slice(-7,-1).filter(x=>x.amount!=null);
  const base=prev.map(o=>o.amount).sort((x,y)=>x-y), mid=Math.floor(base.length/2);
  const usual=base.length<3?null:Math.round((base[mid]+base[Math.floor((base.length-1)/2)])/2);
  const gap=usual==null || a==null?null:a-usual;
  const flag=gap!=null && Math.abs(gap)>=Math.max(2500,Math.abs(usual)*.2);
  return {a,b,delta,pct,usual,gap,flag,n:base.length,partial:!end.closed || prev.some(o=>!o.closed)};
}
function change(s){
  if(s.delta==null)return 'No comparison';
  return signed(s.delta)+(s.pct==null?'':' ('+(s.pct>0?'+':'')+s.pct.toFixed(1)+'%)');
}
function element(root,tag,text='',cls=''){
  const el=document.createElement(tag);
  el.className=cls;el.textContent=text;root.append(el);return el;
}
function vector(root,tag,attrs,text){
  const el=document.createElementNS('http://www.w3.org/2000/svg',tag);
  for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
  if(text!=null)el.textContent=text;
  root.append(el);return el;
}
function graph(root,points,colour,tiny=false){
  const W=tiny?125:600,H=tiny?42:222,x0=tiny?1:78,x1=W-8,top=12,bt=H-(tiny?3:34);
  const amounts=points.flatMap(p=>[p.amount,p.avg]).filter(n=>n!=null);
  const lo=Math.min(0,...amounts),hi=Math.max(1,...amounts);
  const step=(x1-x0)/points.length, x=i=>x0+(i+.5)*step,y=n=>bt-(bt-top)*(n-lo)/(hi-lo);
  const svg=vector(root,'svg',{viewBox:'0 0 '+W+' '+H,role:'img','aria-label':points.map(p=>p.k+' '+cad(p.amount)).join(', ')});
  if(!tiny){
    for(const amount of [...new Set([hi,lo,lo<0?0:Math.round(hi/2)])]){
      vector(svg,'line',{x1:x0,x2:x1,y1:y(amount),y2:y(amount),stroke:'#dce6e1'});
      const label=Math.abs(amount)>=1000000?'$'+(amount/100000).toFixed(1)+'k':'$'+(amount/100).toLocaleString('en-CA',{maximumFractionDigits:amount<100?2:0});
      vector(svg,'text',{x:x0-8,y:y(amount)+5,'text-anchor':'end'},label);
    }
  }
  vector(svg,'line',{x1:x0,x2:x1,y1:y(0),y2:y(0),stroke:'#86a79d'});
  let line='';
  points.forEach((p,i)=>{
    const xx=x(i),bar=step*.62;
    if(p.amount==null){
      vector(svg,'path',{d:'M'+(xx-2)+' '+(y(0)-4)+'h4',stroke:'#728980','stroke-width':2});
    }else{
      const rect=vector(svg,'rect',{x:xx-bar/2,y:Math.min(y(0),y(p.amount))-(p.amount===0?1:0),width:bar,
        height:Math.max(1.6,Math.abs(y(p.amount)-y(0))),fill:colour,rx:tiny?1:3,opacity:p.closed?1:.52});
      vector(rect,'title',{},monthName(p.k)+' · '+cad(p.amount)+' · '+(p.closed?'Reconciled':'Partial')+' · 3-month mean '+cad(p.avg));
    }
    if(p.avg!=null){
      line+=(i>0 && points[i-1].avg!=null?'L':'M')+xx+' '+y(p.avg);
      vector(svg,'circle',{cx:xx,cy:y(p.avg),r:tiny?1.6:3.4,fill:'#ae4c1c',stroke:'#fff','stroke-width':tiny ? .4 : 1});
    }
    if(!tiny && (i===points.length-1 || i%Math.ceil(points.length/6)===0)){
      vector(svg,'text',{x:xx,y:H-9,'text-anchor':i===points.length-1?'end':'middle'},monthName(p.k,false)+' '+p.k.slice(2,4));
    }
  });
  if(line)vector(svg,'path',{d:line,fill:'none',stroke:'#ae4c1c','stroke-width':tiny?1.5:2.8,'stroke-linejoin':'round'});
}
function picker(parent,title,options,selected,cb){
  let box=element(parent,'label',title), sel=element(box,'select');
  for(const [value,label] of options)sel.add(new Option(label,value));
  sel.value=selected;
  sel.onchange=()=>cb(sel.value);
}
function setup(article){
  const view=article.dataset.spending, compact=view==='today', root=article.querySelector('.trend-body');
  let cat='',sub='',count=compact?6:12,only=false;
  function render(){
    root.replaceChildren();
    const key=article.dataset.month||info.current;
    const end=key>info.current?info.current:key;
    const theme=info.colours[cat]||'#146358', n=Math.max(count,7);
    const values=series(end,n,cat,sub), s=stats(values);
    const partialWindow=values.slice(-count).some(p=>!p.closed);
    const mode=end===info.current?'Days 1–'+info.day+' of each month':'Full calendar months';
    const endName=monthName(end), prevName=monthName(offset(end,-1));
    if(!info.rows.length && !closed.size){
      element(root,'p','Add a purchase or a confirmed receipt to start a spending history.');return;
    }
    if(key>end)element(root,'p','Planned month selected. History ends in '+endName+'.','muted');
    const parts=cat?[...new Set(info.rows.filter(r=>r[1]===cat).map(r=>r[2]))].sort():[];
    if(!compact){
      const controls=element(root,'div','','cards trend-options');
      picker(controls,'Category',[['','All spending'],...categories.map(c=>[c,c])],cat,v=>{cat=v;sub='';only=false;render()});
      if(parts.length)picker(controls,'Subcategory',[['','All in '+cat],...parts.map(c=>[c,c])],sub,v=>{sub=v;render()});
      picker(controls,'History',[6,12,24].map(n=>[String(n),n+' months']),String(count),v=>{count=+v;render()});
    }
    element(root,'p',mode+' · '+(partialWindow?'Partial records':'Reconciled records')+' · CAD','muted');
    const headline=element(root,'div','','trend-head');
    element(headline,'strong',cad(s.a));
    element(headline,'span',endName+' · '+(sub||cat||'All spending'));
    element(headline,'b',s.delta==null?'No comparable entry for both months':change(s)+' vs '+prevName);
    if(values.slice(-count).some(p=>p.amount!=null)){
      graph(root,values.slice(-count),theme);
    }else{
      element(root,'p','No recorded amounts in this window. Choose an earlier month or a longer history.');
    }
    element(root,'p','Light bars are partial. Dashes mark missing entries. The orange line averages three consecutive recorded months.','muted');
    if(s.usual!=null && s.a!=null){
      element(root,'p',signed(s.gap)+' vs '+cad(s.usual)+' median across '+s.n+' prior months'+(s.flag?' · Check '+(s.partial?'coverage and charges':'charges'):'')+'.',s.flag?'trend-review':'muted');
    }else if(!compact){
      element(root,'p','A typical amount needs an entry this month and at least three prior months with records in the last six.','muted');
    }
    if(!compact){
      const details=element(root,'details');
      element(details,'summary','Monthly values & coverage');
      const scroll=element(details,'div','','scroll'),table=element(scroll,'table'),tr=element(table,'tr');
      for(const label of ['Month','Recorded','3-month mean','Coverage'])element(tr,'th',label);
      for(const p of values.slice(-count).reverse()){
        const row=element(table,'tr');
        for(const v of [p.k,cad(p.amount),cad(p.avg),p.closed?'Reconciled':p.amount==null?'No entry':'Partial'])element(row,'td',v);
      }
      element(details,'p','Recorded purchases include refunds in their original categories. Income, transfers, card repayments and planned charges are excluded. A missing entry counts as zero only after a reconciled month close.','muted');
    }
    const labels=cat?parts:categories;
    const groups=labels.map(label=>{
      const pts=cat?series(end,n,cat,label):series(end,n,label);
      return {label,pts,s:stats(pts)};
    }).filter(r=>r.pts.slice(-count).some(p=>p.amount!=null && p.amount!==0) || r.s.delta!==null && r.s.delta!==0);
    groups.sort((a,b)=>Number(b.s.flag)-Number(a.s.flag) || Math.abs(b.s.delta||0)-Math.abs(a.s.delta||0) || (b.s.a||0)-(a.s.a||0));
    if(!groups.length)return;
    const top=element(root,'div','','habithead');
    element(top,'h3',cat?'Inside '+cat:compact?'Largest changes':'Category changes');
    if(!compact){
      const filter=element(top,'button',only?'Show all':'Review only ('+groups.filter(g=>g.s.flag).length+')','secondary');
      filter.type='button';filter.onclick=()=>{only=!only;render()};
    }
    const visible=groups.filter(g=>!only || g.s.flag);
    if(!visible.length)element(root,'p','No large differences with enough recorded history.');
    for(const r of visible.slice(0,compact?3:visible.length)){
      const row=element(root,'button','','trend-row');
      row.type='button';row.style.borderLeftColor=info.colours[cat||r.label]||theme;
      const name=element(row,'span',r.label);
      if(r.s.flag)element(name,'small',r.s.partial?'Check coverage':'Review');
      const spark=element(row,'span');
      graph(spark,r.pts.slice(-count),info.colours[cat||r.label]||theme,true);
      const money=element(row,'span',cad(r.s.a));
      element(money,'span',change(r.s),'muted');
      row.onclick=()=>{
        if(compact){
          const link=article.querySelector('a');
          if(link.getAttribute('href').startsWith('#')){
            const panel=document.querySelector('[data-spending=monthly]');
            panel.dispatchEvent(new CustomEvent('pick-expense',{detail:r.label}));
            panel.scrollIntoView({block:'start'});
          }else{
            const url=new URL(link.href);url.searchParams.set('focus',r.label);location.href=url.href;
          }
          return;
        }
        if(cat)sub=r.label;else cat=r.label;
        only=false;render();article.scrollIntoView({block:'start'});
      };
    }
    if(!compact)element(root,'p','Select a row to drill down. Changes compare with '+prevName+'. Review flags require a difference of at least $25 and 20% from the prior median. Partial records can reflect missing charges.','muted');
  }
  article.addEventListener('month-change',render);
  article.addEventListener('pick-expense',e=>{cat=categories.includes(e.detail)?e.detail:'';sub='';only=false;render()});
  const focus=new URLSearchParams(location.search).get('focus');
  if(view==='monthly' && categories.includes(focus))cat=focus;
  render();
}
for(const article of document.querySelectorAll('[data-spending]'))setup(article);
})();

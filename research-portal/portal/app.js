const main = document.querySelector('main'), nav = document.querySelector('nav')
// Views consume semantic colors directly, including inline SVG and Plotly overlays.
function palette([amber,sky,green,rose,violet],colors,family,paper,plot,text,grid,zero,tick,hover,rule=grid,mid=zero){
 return {amber,sky,green,rose,violet,colors,rule,mid,paper,plot,grid,zero,tick,
  axisLine:zero,font:{family,color:text},legend:{family,color:text,size:10},
  hoverlabel:{bgcolor:hover,bordercolor:amber,font:{family,color:text}}}
}
const THEMES={
 bloomberg:palette(['#FF9E00','#38BDF8','#00C875','#FF4D4F','#A78BFA'],
  ['#FF9E00','#B8C6D8','#F18052','#38BDF8','#00C875','#A78BFA'],
  'IBM Plex Mono, monospace','#111418','#0D1014','#E6EDF3','#1E242C','#30363D','#7D8590','#161B22','#22272E','#545D68'),
 editorial:palette(['#1A1917','#4A5D6A','#1B5E3F','#9E2A2B','#6B4C7A'],
  ['#1A1917','#1B5E3F','#9E2A2B','#B07D2B','#4A5D6A','#6B4C7A'],
  'Source Sans 3, sans-serif','#FBF7EE','#FBF7EE','#1A1917','#D5CBB8','#918676','#5C564B','#F7F1E5'),
 swiss:palette(['#0047AB','#475569','#047857','#B91C1C','#B45309'],
  ['#0047AB','#475569','#047857','#B91C1C','#B45309','#0891B2'],
  'Inter, sans-serif','#FFFFFF','#FFFFFF','#0F172A','#DCE2EA','#94A3B8','#475569','#F6F8FA'),
 koyfin:palette(['#22D3EE','#F5B74F','#34D399','#FB7185','#818CF8'],
  ['#22D3EE','#F5B74F','#34D399','#FB7185','#818CF8','#94A3B8'],
  'Plus Jakarta Sans, Inter, sans-serif','#151C27','#151C27','#E6EDF5','#243042','#475569','#8B9BB0','#1B2432'),
 memo:palette(['#262626','#335C67','#4A6B5D','#7C1D35','#8C6239'],
  ['#262626','#7C1D35','#335C67','#4A6B5D','#8C6239','#B39B6E'],
  'Source Sans 3, sans-serif','#FAF8F3','#FAF8F3','#22201E','#DDD6C7','#938B7C','#6B655C','#FFFFFF'),
 claude:palette(['#D97706','#1D4ED8','#059669','#DC2626','#7C3AED'],
  ['#1D4ED8','#D97706','#059669','#7C3AED','#E11D48','#0891B2'],
  'Inter, sans-serif','#FFFFFF','#FFFFFF','#0B0C0D','#E3E7EA','#B8C1C8','#4B545B','#FFFFFF')
}
const validTheme=id=>Object.hasOwn(THEMES,id)
function initialTheme(){
 const id=globalThis.location?.search?.match(/[?&]theme=([^&]*)/)?.[1]
 if(validTheme(id))return id
 try{
  const saved=typeof localStorage!=='undefined' && localStorage.getItem('fin556-theme')
  if(validTheme(saved))return saved
 }catch{} // Storage may be disabled.
 return 'bloomberg'
}
let theme,green,sky,amber,rose,violet,colors
function applyTheme(id){
 theme=THEMES[id]
 ;({green,sky,amber,rose,violet,colors}=theme)
 if(typeof document!=='undefined' && document.documentElement){
  document.documentElement.setAttribute?.('data-theme',id)
  document.querySelectorAll('[data-theme-choice]').forEach(button=>
   button.setAttribute?.('aria-pressed',String(button.dataset.themeChoice===id)))
 }
}
function chooseTheme(id){
 applyTheme(id)
 try{
  if(typeof localStorage!=='undefined')localStorage.setItem('fin556-theme',id)
 }catch{}
 try{
  if(globalThis.history?.replaceState && globalThis.location && typeof URL!=='undefined'){
   const url=new URL(globalThis.location.href)
   url.searchParams.set('theme',id)
   history.replaceState(history.state,'',url)
  }
 }catch{} // Local previews may restrict history updates.
 render(true)
}
applyTheme(initialTheme())
const commands=['Matrix','CME Ladder','Cross-Mkt Futures','Options & Vol','Liquidity Clocks']
const tabs=['Executive Signal Matrix','01  CME Contract-Size Ladder','02  Cross-Market Futures','03  Options & Volatility','04  Intraday Liquidity Clocks']
const paths=[
 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 'M3 7l9-5 9 5-9 5zM3 12l9 5 9-5M3 17l9 5 9-5',
 'M3 18l6-7 4 3 8-10M15 4h6v6M3 22h18',
 'M2 18C10 18 7 5 12 5s2 13 10 13M2 21h20',
 'M4 5h16v16H4zM4 10h16M8 3v4M16 3v4',
 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3.5 2'
]
const icons=[
 'M3 17l3-8h12l3 8zM6 9l4-4h10l-2 4M18 9l2-4 2 8-1 4',
 'M3 17l3-8h12l3 8zM6 9l4-4h10l-2 4M18 9l2-4 2 8-1 4',
 'M4 7l8-4 8 4v10l-8 4-8-4zM4 7l8 4 8-4M12 11v10',
 'M12 2C9 7 5 11 5 15a7 7 0 0 0 14 0c0-4-4-8-7-13zM9 15q0 3 3 3',
 'M3 21L19 5M7 17Q3 4 21 3q0 17-14 14z',
 'M12 22V8M12 9Q7 4 12 2q5 2 0 7M12 15Q5 14 5 8q7 1 7 7M12 20q7-1 7-7-7 1-7 7'
]
const svg=d=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`
const esc=s=>String(s??'—').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
const finite=Number.isFinite
const fmt=(n,d=2,s='')=>finite(n)?n.toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d})+s:'—'
const pct=n=>finite(n)?fmt(100*n,1,'%'):'—'
const pts=n=>finite(n)?(n>0?'+':'')+fmt(n*100,2):'—'
const signed=n=>`<span class="${n>0?'positive':n<0?'negative':''}">${pts(n)}</span>`
const badge=s=>`<span class="badge ${s}">${s}</span>`
const latest=r=>r.series.at(-1)
const heading=(title,sub='')=>`<div class="heading"><h1>${title}</h1><span class="sub">${sub}</span></div>`
const article=(title,body,cls='')=>`<article class="card ${cls}"><h3>${title}</h3>${body}</article>`
const table=(heads,rows)=>`<div class="scroll"><table><thead><tr>${heads.map(h=>`<th class="${h==='Contract'?'symbol':''}">${h}</th>`).join('')}</tr></thead><tbody>${rows.map(([key,...cols])=>`<tr ${key?`data-key="${key}" tabindex="0"`:''}>${cols.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
const metrics=items=>`<div class="metrics">${items.map(([k,v])=>`<div><small>${k}</small><b>${v}</b></div>`).join('')}</div>`
const drop=name=>`<p>Place <code>data/vm_dropin/cme_${name}.json</code> in the project and run <code>python -m pipeline.merge_vm_data</code>.</p>`
const preview='SCHEMA EXAMPLE'
let manifest,futures,options,ladder,clocks,keys,tab=0,key='gold',plots=[]
const title=k=>k[0].toUpperCase()+k.slice(1)
const pair=k=>manifest.commodities[k].prefix+'/'+manifest.commodities[k].cme
const pills=(list,label=pair)=>`<div class="pills">${list.map(k=>`<button data-pick="${k}" aria-pressed="${key===k}" class="${key===k?'selected':''}"><i class="${tab===1&&ladder.is_example_preview?'waiting':'live'}"></i><b>${esc(label(k))}</b> ${title(k)}</button>`).join('')}</div>`

function guide(expanded){
 return `<details class="card guide" ${expanded?'open':''}>
  <summary>Contract codes &amp; exchanges · Liquidity, RV20 and spread units</summary>
  <div class="grid">
   <div>
    <p><b>Futures active in the Feb–Apr 2025 studies</b> · The codes identify families observed during the sample. Individual expiries can trade for only part of it. G, H, J and M mean February, March, April and June. The final 5 denotes 2025.</p>
    <p><b>CME</b> · ES/MES S&amp;P 500 E-mini and Micro E-mini futures, NQ/MNQ Nasdaq-100 and RTY/M2K Russell 2000 (same sizes). BTC/MBT Bitcoin and Micro Bitcoin futures, ETH/MET Ether and Micro Ether. 6E/E7/M6E Euro FX and 6J/J7/MJY Japanese yen (standard, E-mini, Micro). BTCG5 is the February Bitcoin contract.</p>
    <p><b>CBOT</b> · YM/MYM E-mini and Micro E-mini Dow, ZS/XK Soybean and Mini Soybean, ZM Soybean Meal.</p>
    <p><b>COMEX</b> · GC/MGC Gold / Micro Gold futures, SI/SIL Silver / Micro Silver, HG/MHG Copper / Micro Copper. QO, QI and QC are the E-mini versions. 1OZ is one-ounce gold.</p>
    <p><b>NYMEX</b> · CL/MCL/QM WTI Crude Oil / Micro WTI / E-mini WTI futures and NG/MNG/QG Henry Hub Natural Gas (standard, Micro, E-mini).</p>
    <p><b>China</b> · SHFE AU gold, AG silver and CU copper. INE SC crude oil. DCE A No. 1 soybeans and M soybean meal.</p>
   </div>
   <div>
    <p><b>Liquidity</b> measures how easily you can trade without moving the price. China daily flags use activity as a proxy. Futures qualify as liquid with volume ≥ 5,000 contracts and open interest ≥ 10,000. Options require volume ≥ 2,000 and at least 10 active option series (positive volume).</p>
    <p><b>RV20</b> = √252 × sample standard deviation of 20 daily log returns, ln(settlement today / settlement yesterday). This annualized measure needs 21 settlement prices.</p>
    <p><b>Quoted spread</b> = best ask − best bid. Divide by the minimum price increment for ticks, or by the bid–ask midpoint and multiply by 10,000 for basis points (bp). One bp is 0.01%. An IV difference of one volatility point is one percentage point.</p>
    <p><b>Matrix dates</b> · China columns use the latest local session. Cross-market columns use the last matched session in each comparison.</p>
   </div>
  </div>
 </details>`
}

function spark(rows){
 const y=rows.slice(-20).map(r=>r.settle_usd), low=Math.min(...y), range=Math.max(...y)-low||1
 const points=y.map((v,i)=>[2+i*78/(y.length-1),25-22*(v-low)/range].join(',')).join(' ')
 const color=y.at(-1)>=y[0]?green:amber
 return `<svg class="spark" viewBox="0 0 82 28"><polygon points="2,28 ${points} 80,28" fill="${color}" opacity=".11"/><polyline points="${points}" stroke="${color}" stroke-width="1.6" fill="none"/></svg>`
}
function statusBar(){
 const {window_start,window_end,vm_coverage}=manifest
 const sessions=new Set(keys.flatMap(k=>futures[k].series.map(r=>r.trade_date))).size
 document.querySelector('#session').textContent=window_start+' — '+window_end+' / '+sessions+' CN sessions'
 const cn=keys.filter(k=>latest(futures[k])&&latest(options[k])).length
 const feeds=[['CN '+cn+'/'+keys.length,cn===keys.length],['Liq Clock',!!clocks],['CME Ladder',!ladder.is_example_preview&&vm_coverage.cme_ladder.length],
  ['CME Fut',vm_coverage.cme_futures.length],['CME Opt',vm_coverage.cme_options.length]]
 document.querySelector('#feeds').innerHTML=feeds.map(([name,ok])=>`<span class="${ok?'live':'waiting'}">${name} ${ok?'Live':'Await'}</span>`).join('')
}

// Rebase each dominant settlement to the first observation in the chosen window.
let period=0
function comparison(){
 const lines=keys.map(k=>{
  const rows=futures[k].series.slice(-period)
  return rows.map(r=>({date:r.trade_date,value:100*(r.settle_usd/rows[0].settle_usd-1)}))
 })
 const dates=[...new Set(lines.flat().map(r=>r.date))].sort()
 const values=lines.flat().map(r=>r.value)
 const step=Math.max(1,Math.ceil((Math.max(...values)-Math.min(...values))/25))*5
 const low=Math.floor(Math.min(...values)/step)*step, high=Math.ceil(Math.max(...values)/step)*step||step
 const x=i=>12+830*i/Math.max(1,dates.length-1), y=v=>12+174*(high-v)/(high-low)
 let grid=''
 for(let v=low;v<=high;v+=step)grid+=`<path d="M12 ${y(v)}H842" stroke="${v?theme.rule:theme.mid}"/><text x="850" y="${y(v)+4}">${v}%</text>`
 for(let i=0;i<=5;i++){
  const j=Math.round(i*(dates.length-1)/5)
  grid+=`<path d="M${x(j)} 12V186" stroke="${theme.rule}"/><text x="${x(j)}" text-anchor="${i?'middle':'start'}" y="206">${dates[j].slice(5)}</text>`
 }
 const legend=lines.map((line,i)=>`<span style="color:${colors[i]}">${manifest.commodities[keys[i]].prefix} ${line.at(-1).value>0?'+':''}${fmt(line.at(-1).value)}%</span>`).join('')
 const curves=lines.map((line,i)=>`<polyline fill="none" stroke="${colors[i]}" stroke-width="1.8" points="${line.map(r=>x(dates.indexOf(r.date))+','+y(r.value)).join(' ')}"><title>${title(keys[i])}</title></polyline>`).join('')
 return `<section class="card comparison"><h3>CN performance · USD settle <span>${[10,20,0].map(n=>`<button data-period="${n}" aria-pressed="${period===n}">${n?n+'D':'Full'}</button>`).join('')}</span></h3><div class="legend">${legend}</div><svg role="img" aria-label="Percentage change from first displayed settlement by China ticker" viewBox="0 0 890 215">${grid}${curves}</svg></section>`
}
function matrix(){
 const pending='<span class="await">Unavailable</span>'
 const rows=keys.map((k,i)=>{
  const f=latest(futures[k]),o=latest(options[k]),fc=futures[k].cross_market,oc=options[k].cross_market
  const icon=`<span class="icon" style="color:${colors[i]}">${svg(icons[i])}</span>`
  return [k,`<div class="pair">${icon}<div>${title(k)}<small>${pair(k)}</small></div></div>`,
   '$'+fmt(f.settle_usd,k==='copper'?4:2)+`<div class="sub">${manifest.commodities[k].cme_unit}</div>`,spark(futures[k].series),
   pct(f.rv_20d),pct(o.atm_iv),signed(o.iv_rv_spread),signed(o.skew_95_105),badge(f.liquidity_flag),badge(o.liquidity_flag),
   fc?fmt(fc.series.findLast(r=>finite(r.cme_settle_usd))?.spread_zscore_20d):pending,oc?signed(oc.series.findLast(r=>finite(r.cme_atm_iv))?.iv_diff):pending]
 })
 const theses=[
  ['Microstructure & price discovery','Compare information shares across contract sizes. Check session depth and quote bias before choosing where to execute.',sky],
  ['Cross-market basis & lead-lag','Screen two-sigma deviations and test which venue leads. Adjust for FX, VAT and deliverable differences before trading.',green],
  ['Volatility arbitrage & liquidity','Compare implied and realized volatility, then check skew, expiry alignment and active strikes before sizing a spread.',violet],
  ['Intraday liquidity clocks · ES vs BTC',lcThesis(),amber]
 ]
 return '<section class="card matrix">'+heading('Trading Signal Matrix','Row → Futures &nbsp; / &nbsp; ATM IV → Options')+
  table(['Commodity','China settle','20D trend','20D RV','ATM IV','IV − RV<br>vol pts','95–105 skew<br>vol pts','Futures<br>liquidity','Options<br>liquidity','Basis<br>Z-score','CME − CN IV<br>vol pts'],rows)+'</section>'+
  '<div class="overview">'+comparison()+'<section class="card theses"><h3>Trading theses</h3>'+
  theses.map(([t,p,c],i)=>`<button data-tab="${i+1}" style="--accent:${c}"><div class="cardhead"><span class="icon">${svg(paths[i+1])}</span><small>F${i+2} / ${commands[i+1]}</small>↗</div><strong>${t}</strong><p>${p}</p></button>`).join('')+'</section></div>'
}

// Chart definitions are queued until the selected view has been mounted.
const axis=()=>({gridcolor:theme.grid,zerolinecolor:theme.zero,
 ...(theme===THEMES.bloomberg?{}:{linecolor:theme.axisLine,color:theme.font.color}),tickfont:{color:theme.tick,size:10},automargin:true,nticks:6})
const percent=()=>({...axis(),tickformat:'.0%'})
const right=(base=axis())=>({...base,overlaying:'y',side:'right',showgrid:false})
const split=()=>({yaxis:{...percent(),domain:[.4,1]},yaxis2:{...percent(),domain:[0,.29]}})
function trace(name,x,y,color,mode='lines',yaxis='y'){
 const base={name,x,y:y.map(v=>finite(v)?v:null),yaxis,marker:{color,size:6}}
 return mode==='bar'?{...base,type:'bar'}:{...base,type:'scatter',mode,line:{color,width:2}}
}
const series=(rows,field,...args)=>trace(args[0],rows.map(r=>r.trade_date),rows.map(r=>r[field]),...args.slice(1))
function chart(title,data,layout={},extra='',cls='',after=''){
 const id='plot'+plots.length
 plots.push({id,data:data.filter(t=>t.x.length),layout})
 return article(title,extra+`<div class="plot" id="${id}"></div>`+after,cls)
}
function draw({id,data,layout}){
 if(!window.Plotly?.newPlot){const el=document.querySelector('#'+id);if(el)el.textContent='Plotly unavailable. Check CDN access.';return}
 return window.Plotly.newPlot(id,data,{paper_bgcolor:theme.paper,plot_bgcolor:theme.plot,font:{...theme.font,size:11},
  hoverlabel:theme.hoverlabel,
  margin:{l:42,r:22,t:36,b:36},legend:{orientation:'h',y:1.02,yanchor:'bottom',font:theme.legend},hovermode:'closest',xaxis:axis(),yaxis:axis(),...layout},
  {responsive:true,displayModeBar:false,scrollZoom:false})
}
let study
const yy={measure:'midquote',hours:'whole',fine:'midquote',pass:'small'}
function yyControls(field,label,choices){
 return `<div class="yy-controls" role="group" aria-label="${label}"><small>${label}</small>`+
  Object.entries(choices).map(([value,text])=>
   `<button data-yy-${field}="${value}" aria-pressed="${yy[field]===value}">${text}</button>`
  ).join('')+'</div>'
}
function studyView(s){
 if(!s)return ''
 const prices={midquote:'Midquote',microprice:'Microprice'}
 const controls=yyControls('measure','Price measure',prices)+
  yyControls('hours','Hours',{whole:'Whole day',us:'US hours',overnight:'Overnight'})
 const list=items=>'<ul>'+items.map(t=>'<li>'+esc(t)+'</li>').join('')+'</ul>'
 const stats=items=>'<div class="yy-stats">'+items.map(({value,label})=>
  `<div><strong>${esc(value)}</strong><p>${esc(label)}</p></div>`).join('')+'</div>'
 const {btc,attribution:a}=s
 const findings=s.findings.map(f=>`<div class="yy-item"><b>${esc(f.title)}</b><p>${esc(f.text)}</p></div>`).join('')
 const link=(url,label)=>url?`<a href="${esc(url)}" target="_blank" rel="noopener">${label} ↗</a>`:''
 return `<section class="yy">
  ${heading('Yicheng Yang · 60-day contract-size ladder study','<a href="#team-ladder">Jump to team VECM ↓</a>')}
  ${stats(s.kpis)}
  ${s.terms?article('How to read F2 · definitions','<div class="yy-terms">'+s.terms.map(t=>
   `<div class="yy-item"><b>${esc(t.term)}</b><p>${esc(t.text)}</p></div>`).join('')+'</div>'):''}
  <div class="yy-split yy-lead-split">
   ${yyScatterChart(s,yy,controls)}
   ${yyRankingChart(s,yy,'<p>Information share (IS) measures how much price discovery starts in the small contract. Each pair lists the large contract first.</p>')}
  </div>
  ${article('Four findings',findings+'<p><b>Robustness</b> · '+esc(s.robustness)+'</p>','yy-findings')}
  <div class="grid">
   ${yySimulationChart(s)}
   ${yyFineChart(s,yy,yyControls('fine','Price measure',prices))}
   ${article('How much does the tick explain?',list(s.tickNotes),'wide')}
  </div>
  <div class="yy-split">
   ${yyPassChart(s,yy,yyControls('pass','Trade view',{small:'Small → large',large:'Large → small',catch:'Catch-up trades'}))}
   <div class="yy-stack">
    ${article('Three patterns · aggressor-signed trades',
     '<p>Each Trade Summary records a single aggressing order, its side and the resting orders it filled. The aggressor side gives the direction of the trade.</p>'+list(s.patterns))}
    ${article('Impact after 60 s · small minus large',stats(s.impact))}
   </div>
  </div>
  <div class="grid">
   ${article('US hours vs overnight · microprice IS',table(['Pair','US hours','Overnight'],s.hours.map(r=>['',esc(r.pair),fmt(r.us,3),fmt(r.overnight,3)])))}
   ${article('Micro Bitcoin · February expiry',stats([{value:fmt(btc.before,3),label:btc.beforeDays+' days before'},{value:fmt(btc.after,3),label:btc.afterDays+' days after'}])+'<p>'+esc(btc.text)+'</p>')}
   ${s.daily?yyDailyChart(s,yy):''}
   ${article('Method',list(s.method))}
   ${article('Data pipeline',list(s.pipeline))}
   ${article("What I can't claim yet",list(s.limitations))}
   ${s.table?yyTable(s):''}
  </div>
  <aside class="outlook">
   ${article('Forward-looking · Out-of-sample · E-nano (August 2026)',
    '<p>E-nano futures were not listed during the February–April 2025 sample. These predictions concern a proposed smaller equity index contract and are excluded from all estimates.</p>'+list(s.enano.predictions))}
  </aside>
  <p class="yy-source"><b>${esc(a.author)} · ${esc(a.title)}</b> ${link(a.github,'Study code')} ${link(a.claude,'Claude artifact')}<br>${esc(a.text)}</p>
 </section>`
}

function ladderView(){
 const list=keys.filter(k=>ladder.commodities[k]?.length)
 if(!list.includes(key)) key=list[0]
 const rows=ladder.commodities[key]||[], tiers=rows.filter(r=>r.tier)
 const banner=ladder.is_example_preview?`<div class="notice"><b>Team ladder · Illustrative schema only</b>${drop('ladder')}</div>`:''
 const symbols=k=>ladder.commodities[k].filter(r=>r.tier).map(r=>r.symbol).join('/') || manifest.commodities[k].cme
 const session=ladder.is_example_preview?'':' · '+esc(rows[0]?.timestamp?.slice(0,10))+' · Partial session'
 const head=studyView(study)+'<div id="team-ladder">'+
  heading('Our Feb 4, 2025 VECM drill-down (team pipeline)','Module 01'+session)+'</div>'+banner+pills(list,symbols)
 if(!tiers.length)return head+article('Order book snapshots',`<p>${rows.length} snapshots supplied. Export tier statistics for VECM and price discovery charts.</p>`)
 const labels=tiers.map(r=>esc(r.tier)),colors=[amber,sky,green]
 const bars=(fields,get)=>fields.map((f,i)=>trace(esc(f),labels,tiers.map(r=>get(r,f)),colors[i%3],'bar'))
 const sessions=Object.keys(tiers[0].session_volume||{})
 const stamp=ladder.is_example_preview?`<small class="waiting">${preview}</small>`:''
 const leader=tiers.reduce((a,b)=>a.ILS>b.ILS?a:b)
 const summary=metrics([['Contract tiers',tiers.length],['Highest ILS',esc(leader.symbol)],['ILS',pct(leader.ILS)],['IS',pct(leader.IS)],['CS',pct(leader.CS)]])
 const smaller=list.flatMap(k=>{
  const r=ladder.commodities[k].find(r=>r.tier==='Micro'||r.tier==='Mini')
  return r?[['',title(k),esc(r.symbol),r.tier,pct(r.IS),pct(r.CS),pct(r.ILS)]]:[]
 })
 const tierComparison=smaller.length>1?article('Price discovery · Micro and Mini contracts',
  table(['Commodity','Contract','Tier','IS','CS','ILS'],smaller)+
  '<p>Shares are relative to each matching Full contract. The preceding evening is missing. One partial session cannot establish persistent leadership.</p>','wide'):''
 return head+summary+'<div class="grid">'+article('VECM summary',stamp+table(['Tier','Contract','α','t-stat','IS','CS','ILS'],tiers.map(r=>['',esc(r.tier),esc(r.symbol),fmt(r.alpha,4),fmt(r.t_stat),pct(r.IS),pct(r.CS),pct(r.ILS)])),'wide')+
 chart('Price discovery shares',bars(['IS','CS','ILS'],(r,f)=>r[f]),{yaxis:percent(),barmode:'group'},stamp)+
 chart('Session liquidity · contracts',bars(sessions,(r,f)=>r.session_volume?.[f]),{},stamp)+
 chart('Midquote bias · '+(tiers.find(r=>r.midquote_bias_unit)?.midquote_bias_unit||manifest.commodities[key].cme_unit),bars(['Bias'],r=>r.midquote_bias),{},stamp)+
 article('Trading Implications',stamp+'<p>Use IS, CS and ILS to identify the contract that reacts first. Compare session volume and midquote bias before routing an order to a smaller tier. Volume alone cannot establish the cost of crossing the spread.</p>')+tierComparison+'</div>'
}
// Both current exports and older matched-only exports use the China calendar.
function alignedDates(rows,cross){
 const byDate=new Map((cross?.series||[]).map(r=>[r.trade_date,r]))
 return rows.map(({trade_date})=>byDate.get(trade_date)??{trade_date})
}
function dailyChart(title,data,layout={},...args){
 const traces=data.map(t=>t.type==='scatter'?{...t,connectgaps:false}:t)
 return chart(title,traces,{...layout,xaxis:{...axis(),type:'date'}},...args)
}
const cmeInfo = `<button type="button" class="cme-info" aria-label="Why are some CME dates missing?" aria-describedby="cme-dates" aria-expanded="false">ⓘ</button>`
const cmeDates = `<div id="cme-dates" popover="manual" role="tooltip">
 <strong>Why some CME dates are missing</strong>
 <ul>
  <li><b>Apr 4 (Fri):</b> China closed (Qingming Festival); CME VM capture ended early at 10:00 UTC (settlement/activity recovered from Sunday rebroadcasts; closing last trade unavailable).</li>
  <li><b>Apr 5–6 (Sat–Sun):</b> Weekend.</li>
  <li><b>Apr 7 (Mon):</b> Excluded from daily CME futures/options because the VM archive lacks Apr 8 next-day volume/OI reports.</li>
  <li><b>Apr 8–9 (Tue–Wed):</b> No /db_pcaps/ captures on the VM.</li>
  <li><b>Feb 17 &amp; Apr 18:</b> US holidays / no distinct qualifying CME settlement.</li>
  <li><b>Apr 30:</b> Excluded (no next-day volume/OI report in the Feb–Apr archive).</li>
 </ul>
</div>`

function positionCmeDates(){
 const tip=main.querySelector?.('#cme-dates:popover-open')
 if(!tip)return
 const rect=main.querySelector('.cme-info').getBoundingClientRect()
 const {clientWidth:w,clientHeight:h}=document.documentElement
 const above=rect.top-14,below=h-rect.bottom-14
 const useAbove=above>below && tip.scrollHeight+2>below
 tip.style.maxHeight=Math.min(h-16,useAbove?above:below)+'px'
 const top=useAbove?rect.top-6-tip.offsetHeight:rect.bottom+6
 tip.style.left=Math.max(8,Math.min(rect.left,w-tip.offsetWidth-8))+'px'
 tip.style.top=Math.max(8,Math.min(top,h-tip.offsetHeight-8))+'px'
}
function bindCmeDates(){
 const button=main.querySelector?.('.cme-info')
 if(!button)return
 const tip=main.querySelector('#cme-dates')
 let timer
 function show(){
  clearTimeout(timer)
  tip.showPopover()
  positionCmeDates()
 }
 function leave(){
  timer=setTimeout(()=>{
   if(!button.matches(':hover,:focus')&&!tip.matches(':hover'))tip.hidePopover()
  },150)
 }
 button.onmouseenter=button.onfocus=button.onclick=show
 button.onmouseleave=button.onblur=tip.onmouseleave=leave
 tip.onmouseenter=()=>clearTimeout(timer)
 tip.ontoggle=()=>button.setAttribute('aria-expanded',String(tip.matches(':popover-open')))
}
function coverageNote(us,field){
 const missing=us.filter(r=>!finite(r[field])).map(r=>r.trade_date)
 return `<p>${us.length-missing.length} of ${us.length} China sessions have a US observation.${missing.length?' Gaps on '+missing.join(', ')+'.':''}</p>`
}
function soyNote(){
 if(!['soybeans','soymeal'].includes(key))return ''
 const range=k=>{
  const values=(futures[k]?.cross_market?.series||[]).map(r=>r.basis_pct).filter(finite)
  return values.length?fmt(Math.min(...values),0)+'–'+fmt(Math.max(...values),0)+'%':'unavailable'
 }
 return `<p>Soybean basis (${range('soybeans')}) and soymeal basis (${range('soymeal')}) reflect different deliverable specifications and roll dates. DCE A covers domestic non-GMO soybeans, while CBOT ZS permits GMO supply. The meal contracts also differ in grade. These premiums alone do not establish an arbitrage.</p>`
}
function liquidity(rows,opt){
 const prefix=opt?'total_':''
 return [series(rows,prefix+'vol','Daily volume',sky,'bar'),series(rows,prefix+'oi','Open interest',green)]
}
function lead(lag){
 const fits=[lag.us_to_china,lag.china_to_us]
 const names=lag.opening_gaps?['US close → China open','China close → next US open']:['Prior US → China','China → US']
 const note=lag.opening_gaps?'Close-to-close log return vs opening gap. The same-date US session opened the prior evening, so China’s return is paired with the next US open relative to the current US close. Missing prices are excluded.':'US-close → China-open and China-close → US-open require CME opens and closes. Showing settlement-return proxies.'
 const stats=table(['Direction','N','Corr','β','t','R²','Hit'],fits.map((r,i)=>['',names[i],r.n,fmt(r.corr),fmt(r.beta),fmt(r.t_stat),fmt(r.r2),pct(r.hit_rate)]))
 return chart('Lead-lag analysis',fits.map((r,i)=>trace(names[i],r.scatter.map(a=>a[0]),r.scatter.map(a=>a[1]),[green,sky][i],'markers')),
 {xaxis:{...percent(),title:'Signal'},yaxis:{...percent(),title:'Response'}},'<p>'+note+'</p>'+stats)
}
function futuresView(){
 const report=futures[key],rows=report.series,f=latest(report),avg=report.summary.means,cfg=manifest.commodities[key]
 const cross=report.cross_market,us=alignedDates(rows,cross),last=us.findLast(r=>finite(r.cme_settle_usd))
 const kpis=[[cfg.cme_unit,'$'+fmt(f.settle_usd,key==='copper'?4:2)],[cfg.china_unit,'¥'+fmt(f.settle)],['20D realized vol',pct(f.rv_20d)],['Avg daily volume',fmt(avg.vol,0)],['Avg open interest',fmt(avg.oi,0)],['Liquidity',badge(f.liquidity_flag)]]
 if(last)kpis.push(['Basis · '+last.trade_date,fmt(last.basis_pct,2,'%')],['20D Z-score',fmt(last.spread_zscore_20d)])
 const prices=[series(rows,'settle_usd','China · '+cfg.cme_unit,amber),series(rows,'usdcny','USD/CNY (right)',green,'lines','y2')]
 if(key==='copper')prices.push(series(rows,'settle_usd_ex_vat','Ex-VAT',violet))
 if(last)prices.push(series(us,'cme_settle_usd','CME',sky))
 const basis=[series(us,'basis_pct',key==='copper'?'Basis incl. VAT %':'Basis %',green),
  series(us,'spread_zscore_20d','Z (right) · ±2σ',sky,'lines','y2')]
 if(key==='copper'){
  const exVat=us.map(r=>({...r,pctExVat:finite(r.basis_usd_ex_vat)&&r.cme_settle_usd>0?100*r.basis_usd_ex_vat/r.cme_settle_usd:null}))
  basis.push(series(exVat,'pctExVat','Basis ex-VAT %',violet))
 }
 const waiting=t=>article(t,`<div class="empty">${cross?'No overlapping sessions':'US futures unavailable'}${drop('futures')}</div>`)
 const bands=[-2,2].map(y=>({type:'line',xref:'paper',x0:0,x1:1,yref:'y2',y0:y,y1:y,line:{color:rose,dash:'dot',width:1}}))
 return heading('CME Group vs. China Futures',`Module 02 · Feb–Apr 2025 · ${f.dominant_contract} · ${f.trade_date}`)+pills(keys)+metrics(kpis)+'<div class="grid">'+
 dailyChart('<span>Settlement price overlay'+cmeInfo+'</span>',prices,{yaxis2:right()},
  cmeDates+'<p>Prices and basis use exchange settlements. ECB USD/CNY is forward-filled across holidays. US prices are never filled.</p>'+(last?coverageNote(us,'cme_settle_usd'):''))+
 (last?dailyChart('China − CME Group basis & 20D Z-score',basis,
 {yaxis:{...axis(),ticksuffix:'%'},yaxis2:{...right(),autorangeoptions:{include:[-2,2]}},shapes:bands},'<p>Basis is the settlement difference as a percentage of the US price. Z uses the last 20 matched USD differences.'+(key==='copper'?' Z includes VAT. The ex-VAT line divides the China settlement by 1.13 first.':'')+'</p>'+soyNote()):waiting('Cross-market basis & 20D Z-score'))+
 dailyChart('Daily futures liquidity',[...liquidity(rows,false),series(rows,'rv_20d','RV20 (right)',amber,'lines','y2')],{yaxis2:right(percent())})+
 (last?lead(cross.lead_lag):waiting('Lead-lag · US close → China open / China close → next US open'))+
 (last?dailyChart('China / CME Group contract ratios',[series(us,'vol_ratio','Volume',green),series(us,'oi_ratio','Open interest',sky)],{},'<p>'+esc(cross.warnings.join(' '))+'</p>','wide'):'')+
 article('Trading Takeaway',`<p>${last?'Review |Z| ≥ 2 for possible mean reversion after checking rolls and FX.':'Use China turnover and RV20 to size risk while the CME leg is unavailable.'} ${esc(cfg.note)} Copper includes 13% VAT, INE SC is bonded and DCE A is non-GMO. Contract size, trading hours and thin sessions can distort an apparent spread.</p>`,'wide')+'</div>'
}
function optionsView(){
 const report=options[key],rows=report.series,o=latest(report),avg=report.summary.means,f=futures[key]
 const us=alignedDates(rows,report.cross_market),last=us.findLast(r=>finite(r.cme_atm_iv))
 const kpis=[['Avg / latest ATM IV',pct(avg.atm_iv)+' / '+pct(o.atm_iv)],['20D realized vol',pct(latest(f).rv_20d)],['IV − RV · pts',signed(o.iv_rv_spread)],['95–105 skew · pts',signed(o.skew_95_105)],['Avg daily volume',fmt(avg.total_vol,0)],['Active strikes',fmt(o.active_strike_pct,1,'%')],['Liquidity',badge(o.liquidity_flag)]]
 const vol=[series(rows,'atm_iv','China ATM IV',amber),series(f.series,'rv_20d','RV20',sky),series(rows,'iv_rv_spread','IV − RV',green,'bar','y2')]
 const buckets=['0.90','0.95','1.00','1.05','1.10']
 const smile=(label,b,color)=>trace(label,buckets.map(Number),buckets.map(k=>b?.[k]),color,'lines+markers')
 const smiles=[smile('Feb–Apr mean',report.average_smile,sky),smile(report.latest_date,report.latest_smile,green)]
 function term(name,list,color){
  const active=(list||[]).filter(t=>t.vol>0&&finite(t.atm_iv)).sort((a,b)=>a.dte-b.dte)
  return {...trace(name,active.map(t=>t.dte),active.map(t=>t.atm_iv),color,'lines+markers'),
   text:active.map(t=>esc(t.expiry)+' · '+fmt(t.vol,0)+' contracts'),hovertemplate:'%{text}<br>%{x} DTE · %{y:.2%}<extra></extra>'}
 }
 const terms=[term('China',report.latest_term_structure,green)]
 if(last){
  vol.push(series(us,'cme_atm_iv','CME ATM IV',violet),series(us,'iv_diff','CME − China',rose,'lines','y2'))
  smiles.push(smile('CME '+last.trade_date,last.cme_skew_buckets,violet))
  terms.push(term('CME '+last.trade_date,last.cme_term_structure,violet))
 }
 const annotations=terms[0].x.map((x,i)=>({
  x,y:terms[0].y[i],text:terms[0].text[i].replace(/\.[A-Z]+/, '').replace(' · ','<br>').replace(' contracts',''),
  showarrow:false,yshift:i%2?22:-22,font:{color:green,size:10}
 }))
 const counts=[series(rows,'active_strikes','Active strikes',sky),series(rows,'active_strike_pct','Active % (right)',amber,'lines','y2')]
 return heading('Cross-Market IV & Options Surface',`Module 03 · ${o.front_expiry} · ${o.trade_date}`)+pills(keys)+metrics(kpis)+
 '<div class="grid">'+dailyChart('<span>ATM implied and realized volatility'+cmeInfo+'</span>',vol,split(),
  cmeDates+'<p>Lower panel shows China IV minus RV20 and US minus China IV. Black-76 uses annual risk-free rates of 2.0% for China and 4.25% for CME Group. China uses paired option and futures closes for traded options when both are available, otherwise paired settlements. US options use paired settlements.</p>'+(last?coverageNote(us,'cme_atm_iv'):'<p>US options unavailable.</p>'),'wide')+
 chart('Volatility smile · put to call',smiles,{xaxis:{...axis(),title:'Moneyness · K/F',tickvals:buckets.map(Number),tickformat:'.2f'},yaxis:percent()})+
 chart('Term structure · active expiries',terms,{xaxis:{...axis(),title:'Days to expiry'},yaxis:percent(),annotations},'<p class="sub">Hover for expiry month and contract volume.</p>')+
 article('Liquidity & Tradability',`<div class="notice">Tushare daily summaries do not include intraday bid-ask spreads. Illiquid wings and expiries may reflect stale prices or settlement marks. Confirm executable quotes before trading.</div>`,'wide')+
 dailyChart('Daily option activity',liquidity(rows,true))+
 dailyChart('Strike participation',counts,{yaxis2:right({...axis(),ticksuffix:'%'})})+
 article('Vol-Arb Trading Takeaway',`<p>${esc(report.trading_takeaway)} Positive 95%–105% skew means puts carry higher IV than calls. Match maturities and verify wing liquidity before hedging across venues.</p>`,'wide')+'</div>'
}

// ---- 04 Intraday Liquidity Clocks (Jiafeng (Jeff) Li's 5-minute MDP 3.0 buckets, aggregated on the VM) ----
const LC_METRICS=['spread_bp','spread_ticks','depth1_bid','depth5_bid','depth5_ask','imbalance5','rv_bp','volume','coverage']
const LC_MODES={dual:'ES Front vs BTC Feb (Dual-Axis)',es:'ES Front (with optional IQR)',roll:'ESH5 vs ESM5 (includes off-front dates)',btc:'BTC Feb (with optional IQR)'}
const LC_SESS={asia:'Asia',europe:'Europe','europe+us':'Europe+US',us:'US',off:'Off-session'}
const LC_ORDER=['asia','europe','europe+us','us']
let lc={metric:'depth5_bid',mode:'dual',stat:'mean',iqr:true,log:null,norm:'index'}
// The saved metadata defaults to log even for near-one-tick spreads.
const lcInfo=m=>({...clocks.meta.metrics[m],log:m!=='spread_ticks'&&clocks.meta.metrics[m].log})
const lcSeries=k=>clocks.clocks[k]
const lcVals=(k,m,stat)=>m==='coverage'?lcSeries(k).coverage:lcSeries(k)[m][stat]
const lcSM=(sym,metric,session)=>[...clocks.session_means.ES,...clocks.session_means.BTC].find(r=>r.symbol===sym&&r.metric===metric&&r.session===session)
// Jeff's D21 session table (2026-12-19): Asia, Europe, and US = the whole New York session 09:30-16:00 (not the afternoon-only `us` label)
const lcHasST=()=>!!(clocks.session_table&&clocks.session_table.ES&&clocks.session_table.BTC)
const lcST=(sym,metric,session)=>lcHasST()?[...clocks.session_table.ES,...clocks.session_table.BTC].find(r=>r.symbol===sym&&r.metric===metric&&r.session===session):undefined
const lcSess=(sym,metric,session)=>lcST(sym,metric,session)??lcSM(sym,metric,session)
const lcNum=(n,m)=>finite(n)?fmt(n,m==='imbalance5'?4:m==='coverage'?3:Math.abs(n)>=100?1:Math.abs(n)>=10?2:3):'—'
const lcX=()=>lcSeries('ES_front').hour_ct
// Globex maintenance halt 16:00-17:00 CT (Mon-Thu): bins 16:00..16:55 are masked on the clock charts
function lcMask(k,y){
 const {time_ct,halt_share}=lcSeries(k)
 return y.map((v,i)=>halt_share[i]>.1||(time_ct[i]>='16:00'&&time_ct[i]<'17:00')||!finite(v)?null:v)
}
const lcTickText=h=>String(h).padStart(2,'0')+':00'
function lcBands(labels=true){
 const bands=clocks.meta.session_bands_es_front_modal
 const tint={asia:sky,europe:violet,'europe+us':green,us:amber,off:theme.tick}
 const shapes=[],ann=[]
 bands.forEach(b=>{
  const x0=b.start_bin*5/60,x1=b.end_bin*5/60
  shapes.push({type:'rect',xref:'x',yref:'paper',x0,x1,y0:0,y1:1,fillcolor:tint[b.session],opacity:b.session==='off'?.05:.09,line:{width:0},layer:'below'})
  if(labels&&b.end_bin-b.start_bin>=12)ann.push({x:(x0+x1)/2,y:1,yref:'paper',yanchor:'top',text:LC_SESS[b.session],showarrow:false,font:{size:10,color:tint[b.session]}})
 })
 const [c0,c1]=clocks.meta.us_cash_band_ct.map(s=>{const [h,m]=s.split(':').map(Number);return h+m/60})
 shapes.push({type:'rect',xref:'x',yref:'paper',x0:c0,x1:c1,y0:1,y1:1.03,fillcolor:amber,opacity:.9,line:{width:0}})
 shapes.push({type:'rect',xref:'x',yref:'paper',x0:16,x1:17,y0:0,y1:1,fillcolor:theme.tick,opacity:.22,line:{width:0},layer:'below'})
 shapes.push({type:'line',xref:'x',yref:'paper',x0:17,x1:17,y0:0,y1:1,line:{color:theme.tick,dash:'dot',width:1}})
 shapes.push({type:'line',xref:'x',yref:'paper',x0:c0,x1:c0,y0:0,y1:1,line:{color:amber,dash:'dot',width:1.5}})
 if(labels){
  ann.push({x:c0,y:.85,yref:'paper',xanchor:'right',text:'08:30 cash open',showarrow:false,font:{size:10,color:amber},bgcolor:theme.plot})
  ann.push({x:17.1,y:.10,yref:'paper',yanchor:'bottom',xanchor:'left',text:'17:00 reopen',showarrow:false,font:{size:9,color:theme.tick}})
  ann.push({x:16.5,y:0,yref:'paper',yanchor:'bottom',text:labels?'Halt 16:00–17:00 CT':'Halt',showarrow:false,font:{size:9,color:theme.tick}})
 }
 return {shapes,annotations:ann}
}
const lcTimeAxis=()=>({...axis(),range:[0,24],tickvals:[0,2,4,6,8,10,12,14,16,18,20,22,24],ticktext:[0,2,4,6,8,10,12,14,16,18,20,22,24].map(lcTickText),title:{text:'Chicago time (America/Chicago)',font:{size:10}}})
const lcPositive=arrays=>arrays.flat().every(v=>!finite(v)||v>0)
function lcLine(name,y,color,yaxis='y'){
 return {name,x:lcX(),y,type:'scatter',mode:'lines',yaxis,line:{color,width:2},connectgaps:false,
  customdata:lcSeries('ES_front').time_ct,hovertemplate:'%{customdata} CT · %{y:.4~g}<extra>'+name+'</extra>'}
}
function lcRibbon(k,m,color,yaxis='y'){
 if(m==='coverage')return []
 // Plotly can join filled areas across nulls. Fill only contiguous valid runs.
 const c=lcSeries(k),x=lcX(),lo=lcMask(k,c[m].p25),hi=lcMask(k,c[m].p75)
 const ribbons=[]
 for(let i=0;i<x.length;){
  if(lo[i]===null||hi[i]===null){i++;continue}
  const start=i
  while(i<x.length&&lo[i]!==null&&hi[i]!==null)i++
  const common={x:x.slice(start,i),type:'scatter',mode:'lines',line:{width:0,color},hoverinfo:'skip',connectgaps:false,yaxis,legendgroup:k}
  ribbons.push({...common,name:k+' P75',y:hi.slice(start,i),showlegend:false},
   {...common,name:k+' P25–P75',y:lo.slice(start,i),fill:'tonexty',fillcolor:color+'33',showlegend:!ribbons.length})
 }
 return ribbons
}
function lcMain(){
 const m=lc.metric, st=lc.stat, info=lcInfo(m), band=lcBands()
 const layout={xaxis:lcTimeAxis(),shapes:band.shapes,annotations:band.annotations,margin:{l:56,r:56,t:40,b:46}}
 const traces=[], plotted=[]
 const add=(k,name,color,yaxis,withBand)=>{
  if(withBand&&lc.iqr)traces.push(...lcRibbon(k,m,color,yaxis))
  const y=lcMask(k,lcVals(k,m,st)); plotted.push(y)
  traces.push(lcLine(name,y,color,yaxis))
 }
 const label=(st==='median'?'Median ':'Mean ')+info.label
 if(lc.mode==='dual'){
  add('ES_front','ES front · '+st,amber,'y',false)
  add('BTC_Feb','BTC Feb · '+st,sky,'y2',false)
  layout.yaxis={...axis(),title:{text:'ES front · '+info.unit,font:{size:10,color:amber}}}
  layout.yaxis2={...right(),title:{text:'BTC Feb · '+info.unit,font:{size:10,color:sky}}}
 }else if(lc.mode==='es'){
  add('ES_front','ES front · '+st,amber,'y',true)
  layout.yaxis={...axis(),title:{text:label+' · '+info.unit,font:{size:10}}}
 }else if(lc.mode==='btc'){
  add('BTC_Feb','BTC Feb · '+st,sky,'y',true)
  layout.yaxis={...axis(),title:{text:label+' · '+info.unit,font:{size:10}}}
 }else{
  add('ESH5','ESH5 · '+st,amber,'y',true)
  add('ESM5','ESM5 · '+st,violet,'y',true)
  layout.yaxis={...axis(),title:{text:label+' · '+info.unit,font:{size:10}}}
 }
 if(m==='spread_ticks'){layout.yaxis.type='linear';if(layout.yaxis2)layout.yaxis2.type='linear'}
 const useLog=lc.log===null?info.log:lc.log
 if(useLog&&m!=='imbalance5'&&lcPositive(plotted)){
  layout.yaxis={...layout.yaxis,type:'log'}
  if(layout.yaxis2)layout.yaxis2={...layout.yaxis2,type:'log'}
 }
 return {traces,layout}
}
function lcControls(){
 const btn=(attr,val,label,on)=>'<button data-lc-'+attr+'="'+val+'" aria-pressed="'+on+'" class="'+(on?'selected':'')+'">'+label+'</button>'
 const useLog=lc.log===null?lcInfo(lc.metric).log:lc.log
 return '<div class="lc-controls">'+
  '<div class="lc-group"><small>Metric</small><div class="pills lc-pills">'+LC_METRICS.map(m=>btn('metric',m,lcInfo(m).label,lc.metric===m)).join('')+'</div></div>'+
  '<div class="lc-row">'+
   '<div class="lc-group"><small>Comparison</small><div class="pills lc-pills">'+Object.entries(LC_MODES).map(([k,v])=>btn('mode',k,v,lc.mode===k)).join('')+'</div></div>'+
   '<div class="lc-group"><small>Statistic</small><div class="pills lc-pills">'+btn('stat','mean','Mean',lc.stat==='mean')+btn('stat','median','Median',lc.stat==='median')+btn('iqr','toggle','P25–P75 band',lc.iqr)+btn('log','toggle','Log scale',useLog&&lc.metric!=='imbalance5')+'</div></div>'+
  '</div></div>'
}
function lcKpis(){
 const g=(sym,m,s)=>lcSess(sym,m,s)?.mean
 const es=clocks.meta.series.ES_front, btc=clocks.meta.series.BTC_Feb
 const esRatio=g('ES_front','depth5_bid','us')/g('ES_front','depth5_bid','asia')
 const btcRatio=g('S42078358_front','depth5_bid','us')/g('S42078358_front','depth5_bid','asia')
 return metrics([
  ['ES front · UTC dates (cov &gt; 50%)',es.utc_dates+' ('+es.dates_mean_coverage_above_half+')'],
  ['BTC Feb · UTC dates (cov &gt; 50%)',btc.utc_dates+' ('+btc.dates_mean_coverage_above_half+')'],
  ['ES 5-lvl bid depth · US / Asia',fmt(esRatio)+'×'],
  ['BTC 5-lvl bid depth · US / Asia',fmt(btcRatio)+'×'],
  ['5-lvl bid depth · ES US vs Asia',fmt(g('ES_front','depth5_bid','us'),1)+' vs '+fmt(g('ES_front','depth5_bid','asia'),1)],
  ['5-lvl bid depth · BTC US vs Asia',fmt(g('S42078358_front','depth5_bid','us'),1)+' vs '+fmt(g('S42078358_front','depth5_bid','asia'),1)],
  ['Best-bid depth · ES / BTC (US)',fmt(g('ES_front','depth1_bid','us'),2)+' / '+fmt(g('S42078358_front','depth1_bid','us'),2)],
  ['Spread bp · ES / BTC (US mean)',fmt(g('ES_front','spread_bp','us'),3)+' / '+fmt(g('S42078358_front','spread_bp','us'),3)],
  ['RV bp · Europe+US · ES / BTC',fmt(g('ES_front','rv_bp','europe+us'),2)+' / '+fmt(g('S42078358_front','rv_bp','europe+us'),2)]
 ])
}
function lcThesis(){
 if(!clocks)return 'Liquidity-clock summary not loaded (portal/data/liquidity_clocks.json).'
 const g=(sym,m,s)=>lcSess(sym,m,s)?.mean
 return 'ES front 5-level bid depth rises from '+fmt(g('ES_front','depth5_bid','asia'),0)+' contracts in Asia to '+fmt(g('ES_front','depth5_bid','us'),0)+' in US hours, while BTC stays near '+fmt(g('S42078358_front','depth5_bid','us'),0)+'–'+fmt(g('S42078358_front','depth5_bid','asia'),0)+'. Check the session clock before timing execution.'
}
function lcSmall(m){
 const band=lcBands(), info=lcInfo(m)
 const a=lcMask('ES_front',lcVals('ES_front',m,lc.stat)), b=lcMask('BTC_Feb',lcVals('BTC_Feb',m,lc.stat))
 const layout={xaxis:lcTimeAxis(),shapes:band.shapes,annotations:band.annotations.filter(x=>x.text!=='17:00 reopen'),
  yaxis:{...axis(),title:{text:'ES front',font:{size:10,color:amber}}},yaxis2:{...right(),title:{text:'BTC Feb',font:{size:10,color:sky}}},
  margin:{l:50,r:50,t:34,b:42}}
 if(info.log&&lcPositive([a,b])){layout.yaxis.type='log';layout.yaxis2.type='log'}
 return chart(info.label+' · '+lc.stat+' per 5 min',[lcLine('ES front',a,amber),lcLine('BTC Feb',b,sky,'y2')],layout)
}
function lcSessionChart(){
 const m=lc.metric!=='coverage'?lc.metric:'depth5_bid'
 const order=lcHasST()?['asia','europe','us']:LC_ORDER
 const val=(sym,s)=>lcHasST()?lcST(sym,m,s)?.[lc.stat]:lcSM(sym,m,s)?.[lc.stat]
 const norm=lc.norm==='index'
 const get=(sym,s)=>norm?100*val(sym,s)/val(sym,'asia'):val(sym,s)
 const labels=order.map(s=>LC_SESS[s])
 const mk=(sym,name,color)=>({name,x:labels,y:order.map(s=>get(sym,s)),type:'bar',marker:{color},
  customdata:order.map(s=>lcNum(val(sym,s),m)),hovertemplate:'%{x}<br>'+name+': %{customdata}<extra></extra>'})
 const layout={barmode:'group',yaxis:{...axis(),title:{text:norm?'Index, Asia = 100':lcInfo(m).unit,font:{size:10}}},xaxis:{...axis()}}
 return chart('Session '+lc.stat+'s · '+lcInfo(m).label+(norm?' · indexed to Asia':''),[mk('ES_front','ES front',amber),mk('S42078358_front','BTC Feb',sky)],layout,
  '<div class="lc-inline"><button data-lc-norm="index" aria-pressed="'+norm+'">Index (Asia = 100)</button><button data-lc-norm="level" aria-pressed="'+(!norm)+'">Levels</button><span class="sub">Follows the metric and statistic selected above.'+(lcHasST()?' Sessions follow Jeff\'s D21 table: US = whole New York session 09:30–16:00 ET; trusted buckets only (coverage ≥ 50%).':'')+'</span></div>',
  'wide lc-session','<p class="sub lc-note lc-session-note">'+lcThesis()+'</p>')
}
// Daily summaries use UTC dates. The clock above uses Chicago time.
const lcDays=k=>clocks.daily.filter(r=>r.series===k&&r.coverage_mean>=.5)
function lcDaily(){
 const es=lcDays('ES_front'),btc=lcDays('BTC_Feb')
 const mk=(rs,name,color,yaxis='y')=>({name,x:rs.map(r=>r.date),y:rs.map(r=>r.depth5_bid_median),type:'scatter',mode:'lines+markers',yaxis,marker:{color,size:4},line:{color,width:1.6},
  customdata:rs.map(r=>(r.series==='BTC_Feb'?'BTCG5':r.contract)+' · coverage '+fmt(r.coverage_mean*100,1,'%')+' · volume '+fmt(r.volume_total,0)),hovertemplate:'%{x} · %{customdata}<br>%{y:.4~g}<extra>'+name+'</extra>'})
 const roll=es.find(r=>r.contract==='ESM5')?.date
 const shapes=roll?[{type:'line',xref:'x',yref:'paper',x0:roll,x1:roll,y0:0,y1:1,line:{color:violet,dash:'dash',width:1}}]:[]
 const annotations=roll?[{x:roll,y:1,yref:'paper',text:'ESH5 → ESM5',showarrow:false,xanchor:'left',font:{size:10,color:violet}}]:[]
 const march=lcDays('ESH5'),june=lcDays('ESM5')
 const volumes=es.filter(r=>r.date<roll).slice(-1).concat(es.filter(r=>r.date===roll)).map(({date})=>
  date+' · '+[march,june].map(rows=>fmt(rows.find(r=>r.date===date)?.volume_total,0)).join(' / ')).join('<br>')
 return chart('Daily median bid depth · first five levels (contracts)',[mk(es,'ES front',amber),mk(btc,'BTCG5',sky,'y2')],
  {xaxis:{...axis(),type:'date'},yaxis:{...axis(),title:{text:'ES front',font:{size:10,color:amber}}},yaxis2:{...right(),title:{text:'BTCG5',font:{size:10,color:sky}}},shapes,annotations,margin:{l:54,r:54,t:38,b:45}},
  '<p class="sub">Volume handover · ESH5 / ESM5 contracts by UTC date<br>'+volumes+'</p>')
}
function lcDistribution(){
 const rows=lcDays('BTC_Feb').filter(r=>finite(r.rv_bp_mean))
 if(rows.length<2)return article('BTCG5 · realized volatility','Too few covered UTC dates for a distribution.')
 const values=rows.map(r=>r.rv_bp_mean)
 const peak=rows.reduce((a,b)=>a.rv_bp_mean>b.rv_bp_mean?a:b)
 const mean=values.reduce((a,b)=>a+b,0)/values.length
 const sd=Math.sqrt(values.reduce((sum,y)=>sum+(y-mean)**2,0)/(values.length-1))
 return chart('BTCG5 · daily mean of 5-minute realized volatility',[
  {name:'Daily mean',type:'scatter',mode:'markers',x:rows.map(r=>r.date),y:values,
   marker:{size:rows.map(r=>r===peak?10:6),color:rows.map(r=>r===peak?amber:sky)},
   customdata:rows.map(r=>[r.rv_bp_median,r.volume_total,r.coverage_mean]),
   hovertemplate:'%{x}<br>Mean %{y:.2f} bp · median %{customdata[0]:.2f} bp<br>Volume %{customdata[1]:,} · coverage %{customdata[2]:.1%}<extra></extra>'},
  {name:'Daily means',type:'box',xaxis:'x2',x:values.map(()=>'Range'),y:values,boxpoints:false,marker:{color:sky},quartilemethod:'linear'}
 ],{showlegend:false,xaxis:{...axis(),type:'date',domain:[0,.74],tickformat:'%b %d',nticks:4},
  xaxis2:{...axis(),type:'category',domain:[.81,1]},yaxis:{...axis(),title:{text:'bp per 5 min'}},
  shapes:[
   {type:'rect',xref:'x domain',x0:0,x1:1,yref:'y',y0:Math.max(0,mean-sd),y1:mean+sd,fillcolor:sky,opacity:.13,line:{width:0},layer:'below'},
   {type:'line',xref:'x domain',x0:0,x1:1,yref:'y',y0:mean,y1:mean,line:{color:sky,dash:'dot',width:1.2},layer:'below'}
  ],margin:{l:55,r:24,t:18,b:45}},
  '<p class="sub">'+values.length+' of '+clocks.meta.series.BTC_Feb.utc_dates+' UTC dates · mean '+fmt(mean)+' bp · sample SD '+fmt(sd)+' bp (shaded ±1 SD band; box shows middle 50% and median).<br>Peak '+peak.date+' · '+fmt(peak.rv_bp_mean)+' bp · '+fmt(peak.volume_total,0)+' contracts.</p>')
}
function lcNotes(){
 const es=lcSeries('ES_front')
 const volume=t=>fmt(lcMask('ES_front',es.volume.mean)[es.time_ct.indexOf(t)],0)
 return '<p class="sub lc-note"><b>08:30 CT US cash open</b> · ES mean five-minute volume rises from '+volume('08:25')+' contracts at 08:25 to '+volume('08:30')+' at 08:30. The top bar marks 08:30–15:00 CT. Shading follows the most common ES session in each Chicago time slot, adjusted for daylight saving.</p>'+
  '<p class="sub lc-note">Spread and displayed depth are time-weighted within each five-minute bucket. For each time slot, choose the mean or median across days. The optional IQR band spans the 25th to 75th percentiles in single-axis views. Coverage shows the mean across all buckets. Other clock statistics require ≥50% trusted book time. We hide 16:00–16:55 CT and any bin with over 10% halts.</p>'+
  (lc.mode==='roll'?'<p class="lc-info">Full contract histories include thin trading. June (ESM5) was the back month in early February. March (ESH5) ceased to be the front on March 17. Use ES Front for rolled spreads.</p>':'')
}
function clocksView(){
 if(!clocks)return heading('Intraday Liquidity Clocks','Module 04')+article('Liquidity clocks','<div class="empty">portal/data/liquidity_clocks.json is missing.</div>')
 const es=clocks.meta.series.ES_front, btc=clocks.meta.series.BTC_Feb
 const main=lcMain()
 return heading('Intraday Liquidity Clocks · ES vs BTC','Module 04 · Jeff Li\'s 5-minute MDP 3.0 buckets · ES '+es.first_utc_date+' → '+es.last_utc_date+' · BTC '+btc.first_utc_date+' → '+btc.last_utc_date)+
  '<p class="sub">CME · ES S&amp;P 500 E-mini futures (March ESH5 → June ESM5) · one ES tick = 0.25 index points. BTC Feb-2025 front (BTCG5) · Bitcoin futures, February expiry.</p>'+
  lcKpis()+lcControls()+
  '<div class="grid">'+chart('24-hour liquidity clock · '+lcInfo(lc.metric).label,main.traces,{...main.layout},
   lcNotes(),'wide lc-main')+
  lcSmall('spread_bp')+lcSmall('depth5_bid')+lcSmall('rv_bp')+lcSmall('volume')+
  lcSessionChart()+
  '<p class="sub wide">Both daily charts exclude UTC dates with mean book coverage below 50%, including short Sunday fragments. Hover for date-level coverage and volume.</p>'+
  lcDaily()+lcDistribution()+
  '</div>'
}

function render(preserve=false){
 const x=window.scrollX??0,y=window.scrollY??0
 const scrollers=()=>[...document.querySelectorAll('.scroll,.pills')]
 const offsets=preserve?scrollers().map(el=>el.scrollLeft):[]
 document.querySelectorAll('.js-plotly-plot').forEach(el=>window.Plotly?.purge?.(el))
 plots=[]
 nav.innerHTML=tabs.map((t,i)=>`<button data-tab="${i}" title="${t}" aria-pressed="${tab===i}" class="${tab===i?'selected':''}"><kbd>F${i+1}</kbd>${commands[i]}</button>`).join('')
 const expanded=main.querySelector?.('.guide')?.open
 main.innerHTML=guide(expanded)+[matrix,ladderView,futuresView,optionsView,clocksView][tab]()
 bindCmeDates()
 plots.forEach(draw)
 if(preserve){
  scrollers().forEach((el,i)=>el.scrollLeft=offsets[i]??0)
  window.scrollTo?.(x,y)
  return
 }
 document.querySelector('.pills .selected')?.scrollIntoView?.({block:'nearest',inline:'nearest'})
 window.scrollTo?.(0,0)
}
async function load(name){
 const response=await fetch('./data/'+name+'.json',{cache:'no-store'})
 if(!response.ok)throw Error(name)
 return response.json()
}
async function init(){
 ;[manifest,futures,options]=await Promise.all(['manifest','futures','options'].map(load))
 ;[clocks,study]=await Promise.all(['liquidity_clocks','yicheng_study'].map(name=>load(name).catch(()=>null)))
 keys=Object.keys(manifest.commodities)
 document.querySelector('#fx').textContent=manifest.fx_sources.join(', ')
 if(manifest.vm_coverage.cme_ladder.length)ladder=await load('cme_ladder').catch(()=>null)
 ladder??=await load('cme_ladder.schema_example')
 statusBar()
 render()
 window.addEventListener?.('resize',positionCmeDates)
 window.addEventListener?.('scroll',positionCmeDates)
 window.addEventListener?.('keydown',e=>{
  if(e.key==='Escape')main.querySelector?.('#cme-dates:popover-open')?.hidePopover()
  if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey||!/^F[1-5]$/.test(e.key))return
  e.preventDefault()
  tab=Number(e.key.slice(1))-1
  render()
  nav.querySelector?.('.selected')?.focus()
 })
 document.addEventListener('click',e=>{
  const yyHit=e.target.closest('[data-yy-measure],[data-yy-hours],[data-yy-fine],[data-yy-pass]')
  if(yyHit){
   const field=Object.keys(yy).find(f=>yyHit.dataset['yy'+title(f)]!==undefined)
   if(field){
    yy[field]=yyHit.dataset['yy'+title(field)]
    render(true)
    document.querySelector('[data-yy-'+field+'][aria-pressed=true]')?.focus?.({preventScroll:true})
    return
   }
  }
  const lcHit=e.target.closest('[data-lc-metric],[data-lc-mode],[data-lc-stat],[data-lc-iqr],[data-lc-log],[data-lc-norm]')
  const lcBtn=lcHit&&['lcMetric','lcMode','lcStat','lcIqr','lcLog','lcNorm'].some(k=>lcHit.dataset?.[k]!==undefined)?lcHit:null
  if(lcBtn){
   const d=lcBtn.dataset
   if(d.lcMetric){lc.metric=d.lcMetric;lc.log=null}
   else if(d.lcMode)lc.mode=d.lcMode
   else if(d.lcStat)lc.stat=d.lcStat
   else if(d.lcIqr)lc.iqr=!lc.iqr
   else if(d.lcLog)lc.log=!(lc.log===null?lcInfo(lc.metric).log:lc.log)
   else if(d.lcNorm)lc.norm=d.lcNorm
   const attr=[...lcBtn.attributes].map(a=>a.name).find(n=>n.startsWith('data-lc-')), val=lcBtn.getAttribute(attr)
   render(true)
   document.querySelector('['+attr+'="'+val+'"]')?.focus?.({preventScroll:true})
   return
  }
  const target=e.target.closest('[data-theme-choice],[data-tab],[data-key],[data-pick],[data-period]')
  if(!target)return
  const d=target.dataset
  if(validTheme(d.themeChoice))return chooseTheme(d.themeChoice)
  if(d.period!==undefined){
   period=Number(d.period)
   document.querySelector('.comparison').outerHTML=comparison()
   document.querySelector('[data-period="'+period+'"]')?.focus?.()
   return
  }
  if(d.key){key=d.key;tab=e.target.closest('td')?.cellIndex===4?3:2}
  else if(d.pick)key=d.pick
  else if(d.tab!==undefined)tab=Number(d.tab)
  else return
  render(tab===1 && !!d.pick)
  document.querySelector(d.tab!==undefined?'nav .selected':'.pills .selected')?.focus?.({preventScroll:true})
 })
 main.addEventListener('keydown',e=>{
  if(e.target.dataset.key&&e.key==='Enter')e.target.click()
 })
 document.querySelector('#print').onclick=()=>window.print?.()
}
document.addEventListener('DOMContentLoaded',()=>init().catch(err=>{
 main.textContent='Unable to load the research portal. Check local files and server. '+err.message
}))

// Use numeric row positions so the trade chart can reserve a line for each group.
function yyBars(title,rows,extra,cls,{range=[0,1],shapes=[]}={}){
 const y=[],annotations=[]
 rows.forEach((row,i)=>{
  if(row.group && row.group!==rows[i-1]?.group){
   annotations.push({x:0,xref:'paper',xanchor:'left',y:i+annotations.length,
    text:'<b>'+esc(row.group)+'</b>',showarrow:false,font:{color:theme.font.color,size:11}})
  }
  y.push(i+annotations.length)
 })
 return chart(title,[{
  name:title,type:'bar',orientation:'h',x:rows.map(r=>r.value),y,width:.64,
  marker:{color:rows.map(r=>r.color)},text:rows.map(r=>r.text),textposition:'outside',
  textfont:{color:theme.font.color,size:11},cliponaxis:false,constraintext:'none',
  customdata:rows.map(r=>esc(r.detail||r.label)),hovertemplate:'%{customdata} · %{text}<extra></extra>'
 }],{
  margin:{l:92,r:30,t:8,b:30},shapes,annotations,
  xaxis:{...axis(),range,fixedrange:true,zerolinecolor:theme.tick},
  yaxis:{...axis(),fixedrange:true,range:[y.at(-1)+.55,-.55],tickmode:'array',tickvals:y,
   ticktext:rows.map(r=>esc(r.label)+'  '),tickfont:{color:theme.font.color,size:11},
   showgrid:false,zeroline:false}
 },extra,cls)
}
function yyLegend(items,note=''){
 return '<div class="yy-legend sub">'+items.map(([name,color])=>
  `<span><b style="color:${color}">■</b> ${esc(name)}</span>`).join('')+note+'</div>'
}
function yyScatterChart(study,state,controls){
 const title="Who leads: the small contract's share of price discovery"
 const ranking=study.rankings[state.measure][state.hours]
 const dark=theme===THEMES.bloomberg||theme===THEMES.koyfin
 const sameColor=dark?'#FFFFFF':'#1D4ED8', coarseColor=theme===THEMES.claude?'#E11D48':'#EF4444'
 const red=theme===THEMES.claude?'#DC2626':'#EF4444'
 const hoursName={whole:'whole day',us:'US hours',overnight:'overnight'}
 const measureName={midquote:'midquote',microprice:'microprice'}
 const labels={'NQ–MNQ':'Micro Nasdaq','BTC–MBT':'Micro Bitcoin','GC–1OZ':'1-oz gold'}
 const is=new Map(ranking.map(r=>[r.pair,r.value]))
 const trace=(tick,name,symbol,color)=>{
  const rows=study.pairs.filter(p=>p.tick===tick)
  return {name,type:'scatter',mode:'markers+text',x:rows.map(p=>p.trading_share),y:rows.map(p=>is.get(p.pair)),
   text:rows.map(p=>labels[p.pair]||''),textposition:rows.map(p=>p.pair==='GC–1OZ'?'middle right':'top center'),
   textfont:{color:theme.font.color,size:11},
   marker:{symbol,size:tick==='same'?11:12,color:tick==='same'?(dark?'rgba(255,255,255,.85)':color):color,
    line:{color:tick==='same'?(dark?'#FFFFFF':color):coarseColor,width:1.5}},
   customdata:rows.map(p=>[esc(p.name),esc(p.pair)+' · '+esc(p.asset),esc(p.trading_share_pct),
    p.tick==='same'?'Tick same as the large contract':'Tick '+p.tick_ratio+'× the large contract',
    fmt(is.get(p.pair),3)+' ('+measureName[state.measure]+', '+hoursName[state.hours]+')']),
   hovertemplate:'<b>%{customdata[0]}</b><br>%{customdata[1]}<br>Small contract\'s trading share %{customdata[2]}<br>%{customdata[3]}<br>Information share %{customdata[4]}<extra></extra>',
   cliponaxis:false}
 }
 const traces=[trace('same','Small contract has the same tick','circle',sameColor),
  trace('coarse','Small contract has a coarser tick','triangle-up',coarseColor)]
 return chart(title,traces,{
  margin:{l:52,r:30,t:34,b:52},showlegend:true,
  legend:{orientation:'h',y:1.02,yanchor:'bottom',font:theme.legend},
  xaxis:{...axis(),type:'log',title:{text:"Small contract's share of trading (log scale)",font:{color:theme.font.color,size:11}},
   tickmode:'array',tickvals:[.0001,.001,.01,.1],ticktext:['0.01%','0.1%','1%','10%'],fixedrange:true,range:[Math.log10(.00008),Math.log10(.4)]},
  yaxis:{...axis(),range:[0,.75],tickmode:'array',tickvals:[0,.25,.5,.75],ticktext:['0.00','0.25','0.50','0.75'],fixedrange:true},
  shapes:[{type:'line',xref:'paper',x0:0,x1:1,y0:.5,y1:.5,layer:'below',line:{color:red,dash:'dash',width:1}}],
  annotations:[{xref:'paper',x:.99,y:.5,yanchor:'bottom',text:'even split',showarrow:false,font:{color:red,size:10}}]
 },controls,'yy-scatter','<p class="yy-caption">One point per pair: a large contract and its smaller sibling on the same underlying. Right means the small one takes more of the trading; up means it moves the price first more often. 0.5 is an even split. Hover or tap a point.</p>')
}
function yyRankingChart(study,state,controls){
 const title='All 21 pairs, ranked', ranking=study.rankings[state.measure][state.hours]
 const assets=theme===THEMES.claude
  ? {'Equity index':'#1D4ED8',Metals:'#D97706',Energy:'#059669',FX:'#7C3AED',Crypto:'#E11D48'}
  : {'Equity index':sky,Metals:amber,Energy:green,FX:rose,Crypto:violet}
 const legend=yyLegend(Object.entries(assets),'<span>◆ Coarser small-contract tick</span><span>┄ Even split at 0.5</span>')
 const rows=ranking.map(({pair,value})=>{
  const {asset,tick}=study.pairs.find(p=>p.pair===pair)
  return {label:(tick==='coarse'?'◆ ':'')+pair,value,text:fmt(value,3),color:assets[asset],
   detail:pair+' · '+asset+' · '+(tick==='coarse'?'Coarser tick':'Same tick')}
 })
 return yyBars(title,rows,controls+legend,'yy-ranking',{shapes:[
  {type:'line',x0:.5,x1:.5,yref:'paper',y0:0,y1:1,layer:'below',line:{color:theme===THEMES.claude?rose:theme.font.color,dash:'dash',width:1}}
 ]})
}
function yySimulationChart(study){
 const {bars,truth}=study.simulation, reference=theme===THEMES.claude?rose:amber
 return chart('Tick size simulation · midquote information share',[{
  name:'Simulated share',type:'bar',x:bars.map(r=>r.multiplier+'×'),y:bars.map(r=>r.value),
  text:bars.map(r=>fmt(r.value,2)),textposition:'outside',textfont:{color:theme.font.color},
  hovertemplate:'%{x} tick · %{text}<extra></extra>',marker:{color:theme===THEMES.claude?amber:sky}
 }],{
  margin:{l:40,r:18,t:12,b:30},bargap:.42,
  xaxis:{...axis(),type:'category',fixedrange:true,showgrid:false},
  yaxis:{...axis(),range:[0,.6],fixedrange:true},
  shapes:[{type:'line',xref:'paper',x0:0,x1:1,y0:truth,y1:truth,layer:'below',line:{color:reference,dash:'dash',width:1}}],
  annotations:[{xref:'paper',x:1,xanchor:'right',y:truth,yanchor:'bottom',showarrow:false,
   text:'Truth '+fmt(truth,2),font:{color:reference}}]
 },'<p>Both contracts are equally informed. Only the small contract’s tick changes, from the same size to five times as large.</p>','yy-sim')
}
function yyFineChart(study,state,controls){
 const rows=study.fine[state.fine].map(({label,value})=>({
  label:label.split(': ').at(-1),detail:label,value,text:(value>0?'+':'')+fmt(value,3),color:value<0?rose:green
 }))
 return yyBars('Fine tick minus coarse tick · mean daily IS difference',rows,controls,'yy-fine',{range:[-.2,.6]})
}
function yyPassChart(study,state,controls){
 const rows=study.pass.map(r=>({
  label:r.label,group:r.group,value:r[state.pass],text:fmt(r[state.pass],state.pass==='catch'?2:3),
  color:r.tick==='coarse'?amber:sky
 }))
 const legend=yyLegend([['Same tick',sky],['Coarser tick',amber]])
 return yyBars('Pass-through within 1 ms · small / large',rows,
  controls+'<p>'+esc(study.passCaptions[state.pass])+'</p>'+legend,'yy-pass')
}
// Daily 1 ms information share of the small contract, one dot per session date.
function yyDailyChart(study,state){
 const key=state.measure==='midquote'?'mid':'mic', price=state.measure==='midquote'?'Midquote':'Microprice'
 const nq=study.daily['NQ-MNQ|'+key]||[], bt=study.daily['BTC-MBT|'+key]||[], cut=study.btc.split
 const groups=[['Micro Nasdaq-100',nq,sky],['Micro Bitcoin · 2nd month',bt.filter(r=>r[0]<cut),amber],
  ['Micro Bitcoin · front month',bt.filter(r=>r[0]>=cut),amber]]
 const data=groups.map(([name,rows,color])=>({name,type:'violin',x:rows.map(()=>name),y:rows.map(r=>r[1]),
  text:rows.map(r=>r[0]),line:{color,width:1.5},fillcolor:/^#[0-9a-f]{6}$/i.test(color)?color+'59':color,
  box:{visible:true,width:.16,fillcolor:'rgba(0,0,0,0)',line:{color:theme.font.color,width:1}},
  meanline:{visible:false},points:'all',jitter:.4,pointpos:0,marker:{size:3.5,color:theme.font.color,opacity:.75},
  spanmode:'hard',showlegend:false,
  hovertemplate:'%{text} · IS %{y:.3f}<extra>'+name+'</extra>'}))
 return chart('Daily information share · '+price,data,{
  margin:{l:40,r:18,t:12,b:30},violinmode:'overlay',
  xaxis:{...axis(),type:'category',fixedrange:true,showgrid:false},yaxis:{...axis(),range:[0,1],fixedrange:true},
  shapes:[{type:'line',xref:'paper',x0:0,x1:1,y0:.5,y1:.5,layer:'below',line:{color:theme.font.color,dash:'dash',width:1}}]
 },'<p>One dot per session date, with the middle half of days boxed. The February Bitcoin contracts are not in the study’s contract list, so the ladder uses the March contracts throughout: the second month until '+
  esc(cut)+', the front month afterwards. The price measure follows the ranking toggle.</p>','yy-daily')
}
function yyTable(study){
 const rows=study.table.map(r=>['',esc(r.pair),fmt(r.is_mid,3)+' <small>['+fmt(r.lo,3)+', '+fmt(r.hi,3)+']</small>',
  fmt(r.cs_mid,3),fmt(r.ils_mid,3),fmt(r.is_mic,3),fmt(r.notional,3),fmt(r.k,1),esc(r.asset),esc(r.large)+' · '+esc(r.small)])
 return article('All 21 ladders · full results',table(['Pair','IS mid [bounds]','CS mid','ILS mid','IS micro',
  'Notional share','Tick k','Asset','Large · small contract'],rows)+
  '<p>Means over session dates of the small contract’s shares, 1 ms grid. Bounds are the low and high Hasbrouck bounds with midquotes. Notional share and tick k as defined above.</p>','wide')
}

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
  'Source Sans 3, sans-serif','#FAF8F3','#FAF8F3','#22201E','#DDD6C7','#938B7C','#6B655C','#FFFFFF')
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
const commands=['Matrix','CME Ladder','Cross-Mkt Futures','Options & Vol']
const tabs=['Executive Signal Matrix','01  CME Contract-Size Ladder','02  Cross-Market Futures','03  Options & Volatility']
const paths=[
 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 'M3 7l9-5 9 5-9 5zM3 12l9 5 9-5M3 17l9 5 9-5',
 'M3 18l6-7 4 3 8-10M15 4h6v6M3 22h18',
 'M2 18C10 18 7 5 12 5s2 13 10 13M2 21h20',
 'M4 5h16v16H4zM4 10h16M8 3v4M16 3v4'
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
const preview='AWAITING VM DATA — SCHEMA PREVIEW'
let manifest,futures,options,ladder,keys,tab=0,key='gold',plots=[]
const title=k=>k[0].toUpperCase()+k.slice(1)
const pair=k=>manifest.commodities[k].prefix+'/'+manifest.commodities[k].cme
const pills=list=>`<div class="pills">${list.map(k=>`<button data-pick="${k}" aria-pressed="${key===k}" class="${key===k?'selected':''}"><i class="${tab===1&&ladder.is_example_preview?'waiting':'live'}"></i><b>${pair(k)}</b> ${title(k)}</button>`).join('')}</div>`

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
 const feeds=[['CN '+cn+'/'+keys.length,cn===keys.length],['CME Ladder',!ladder.is_example_preview&&vm_coverage.cme_ladder.length],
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
 const pending='<span class="await">Await VM</span>'
 const rows=keys.map((k,i)=>{
  const f=latest(futures[k]),o=latest(options[k]),fc=futures[k].cross_market,oc=options[k].cross_market
  const icon=`<span class="icon" style="color:${colors[i]}">${svg(icons[i])}</span>`
  return [k,`<div class="pair">${icon}<div>${title(k)}<small>${pair(k)}</small></div></div>`,
   '$'+fmt(f.settle_usd,k==='copper'?4:2)+`<div class="sub">${manifest.commodities[k].cme_unit}</div>`,spark(futures[k].series),
   pct(f.rv_20d),pct(o.atm_iv),signed(o.iv_rv_spread),signed(o.skew_95_105),badge(f.liquidity_flag),badge(o.liquidity_flag),
   fc?fmt(latest(fc)?.spread_zscore_20d):pending,oc?signed(latest(oc)?.iv_diff):pending]
 })
 const theses=[
  ['Microstructure & price discovery','Compare information shares across contract sizes. Check session depth and quote bias before choosing where to execute.',sky],
  ['Cross-market basis & lead-lag','Screen two-sigma deviations and test which venue leads. Adjust for FX, VAT and deliverable differences before trading.',green],
  ['Volatility arbitrage & liquidity','Compare implied and realized volatility, then check skew, expiry alignment and active strikes before sizing a spread.',violet]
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
function chart(title,data,layout={},extra='',cls=''){
 const id='plot'+plots.length
 plots.push({id,data:data.filter(t=>t.x.length),layout})
 return article(title,extra+`<div class="plot" id="${id}"></div>`,cls)
}
function draw({id,data,layout}){
 if(!window.Plotly?.newPlot){const el=document.querySelector('#'+id);if(el)el.textContent='Plotly unavailable. Check CDN access.';return}
 return window.Plotly.newPlot(id,data,{paper_bgcolor:theme.paper,plot_bgcolor:theme.plot,font:{...theme.font,size:11},
  hoverlabel:theme.hoverlabel,
  margin:{l:42,r:22,t:36,b:36},legend:{orientation:'h',y:1.02,yanchor:'bottom',font:theme.legend},hovermode:'closest',xaxis:axis(),yaxis:axis(),...layout},
  {responsive:true,displayModeBar:false,scrollZoom:false})
}
function ladderView(){
 const list=Object.keys(ladder.commodities).filter(k=>ladder.commodities[k].length)
 if(!list.includes(key)) key=list[0]
 const rows=ladder.commodities[key]||[], tiers=rows.filter(r=>r.tier)
 const banner=ladder.is_example_preview?`<div class="notice"><b>AWAITING YICHENG VM DATA — SCHEMA PREVIEW ONLY</b>${drop('ladder')}</div>`:''
 const head=heading('CME Contract-Size Ladder',"Module 01 · Yicheng’s research")+banner+pills(list)
 if(!tiers.length)return head+article('Order book snapshots',`<p>${rows.length} snapshots supplied. Export tier statistics for VECM and price discovery charts.</p>`)
 const labels=tiers.map(r=>esc(r.tier)),colors=[amber,sky,green]
 const bars=(fields,get)=>fields.map((f,i)=>trace(esc(f),labels,tiers.map(r=>get(r,f)),colors[i%3],'bar'))
 const sessions=Object.keys(tiers[0].session_volume||{})
 const stamp=ladder.is_example_preview?`<small class="waiting">${preview}</small>`:''
 const leader=tiers.reduce((a,b)=>a.ILS>b.ILS?a:b)
 const summary=metrics([['Contract tiers',tiers.length],['Highest ILS',esc(leader.symbol)],['ILS',pct(leader.ILS)],['IS',pct(leader.IS)],['CS',pct(leader.CS)]])
 return head+summary+'<div class="grid">'+article('VECM summary',stamp+table(['Tier','Contract','α','t-stat','IS','CS','ILS'],tiers.map(r=>['',esc(r.tier),esc(r.symbol),fmt(r.alpha,4),fmt(r.t_stat),pct(r.IS),pct(r.CS),pct(r.ILS)])),'wide')+
 chart('Price discovery shares',bars(['IS','CS','ILS'],(r,f)=>r[f]),{yaxis:percent(),barmode:'group'},stamp)+
 chart('Session liquidity · contracts',bars(sessions,(r,f)=>r.session_volume?.[f]),{},stamp)+
 chart('Midquote bias · '+(tiers.find(r=>r.midquote_bias_unit)?.midquote_bias_unit||manifest.commodities[key].cme_unit),bars(['Bias'],r=>r.midquote_bias),{},stamp)+
 article('Trading Implications',stamp+'<p>Use IS, CS and ILS to identify the contract that reacts first. Compare session volume and midquote bias before routing an order to a smaller tier. Volume alone cannot establish the cost of crossing the spread.</p>')+'</div>'
}
function liquidity(rows,opt){
 const prefix=opt?'total_':''
 return [series(rows,prefix+'vol','Daily volume',sky,'bar'),series(rows,prefix+'oi','Open interest',green)]
}
function lead(lag){
 const fits=[lag.us_to_china,lag.china_to_us]
 const names=lag.opening_gaps?['US close → China open','China close → US open']:['Prior US → China','China → US']
 const note=lag.opening_gaps?'Opening gap vs preceding close-to-close return':'US-close → China-open and China-close → US-open require CME opens and closes. Showing settlement-return proxies.'
 const stats=table(['Direction','N','Corr','β','t','R²','Hit'],fits.map((r,i)=>['',names[i],r.n,fmt(r.corr),fmt(r.beta),fmt(r.t_stat),fmt(r.r2),pct(r.hit_rate)]))
 return chart('Lead-lag analysis',fits.map((r,i)=>trace(names[i],r.scatter.map(a=>a[0]),r.scatter.map(a=>a[1]),[green,sky][i],'markers')),
 {xaxis:{...percent(),title:'Signal'},yaxis:{...percent(),title:'Response'}},'<p>'+note+'</p>'+stats)
}
function futuresView(){
 const report=futures[key],rows=report.series,f=latest(report),avg=report.summary.means,cfg=manifest.commodities[key]
 const cross=report.cross_market,us=cross?.series||[],last=us.at(-1)
 const kpis=[[cfg.cme_unit,'$'+fmt(f.settle_usd,key==='copper'?4:2)],[cfg.china_unit,'¥'+fmt(f.settle)],['20D realized vol',pct(f.rv_20d)],['Avg daily volume',fmt(avg.vol,0)],['Avg open interest',fmt(avg.oi,0)],['Liquidity',badge(f.liquidity_flag)]]
 if(last)kpis.push(['Basis',fmt(last.basis_pct,2,'%')],['20D Z-score',fmt(last.spread_zscore_20d)])
 const prices=[series(rows,'settle_usd','China · '+cfg.cme_unit,amber),series(rows,'usdcny','USD/CNY (right)',green,'lines','y2')]
 if(key==='copper')prices.push(series(rows,'settle_usd_ex_vat','Ex-VAT',violet))
 if(last)prices.push(series(us,'cme_settle_usd','CME',sky))
 const waiting=t=>article(t,`<div class="empty">${cross?'No overlapping sessions':'Awaiting VM CME Futures'}${drop('futures')}</div>`)
 const bands=[-2,2].map(y=>({type:'line',xref:'paper',x0:0,x1:1,yref:'y2',y0:y,y1:y,line:{color:rose,dash:'dot',width:1}}))
 return heading('CME/CBOT vs. China Futures',`Module 02 · Feb–Apr 2025 · ${f.dominant_contract} · ${f.trade_date}`)+pills(keys)+metrics(kpis)+'<div class="grid">'+
 chart('Settlement price overlay',prices,{yaxis2:right()})+
 (last?chart('China − CME basis & 20D Z-score',[series(us,'basis_pct','Basis %',green),series(us,'spread_zscore_20d','Z (right) · ±2σ',sky,'lines','y2')],
 {yaxis:{...axis(),ticksuffix:'%'},yaxis2:{...right(),autorangeoptions:{include:[-2,2]}},shapes:bands},'<p>Last matched session · '+last.trade_date+'</p>'):waiting('Cross-market basis & 20D Z-score'))+
 chart('Daily futures liquidity',[...liquidity(rows,false),series(rows,'rv_20d','RV20 (right)',amber,'lines','y2')],{yaxis2:right(percent())})+
 (last?lead(cross.lead_lag):waiting('Lead-lag · US close → China open / China close → US open'))+
 (last?chart('China / CME contract ratios',[series(us,'vol_ratio','Volume',green),series(us,'oi_ratio','Open interest',sky)],{},'<p>'+esc(cross.warnings.join(' '))+'</p>','wide'):'')+
 article('Trading Takeaway',`<p>${last?'Review |Z| ≥ 2 for possible mean reversion after checking rolls and FX.':'Use China turnover and RV20 to size risk while the CME leg is unavailable.'} ${esc(cfg.note)} Copper includes 13% VAT, INE SC is bonded and DCE A is non-GMO. Contract size, trading hours and thin sessions can distort an apparent spread.</p>`,'wide')+'</div>'
}
function optionsView(){
 const report=options[key],rows=report.series,o=latest(report),avg=report.summary.means,f=futures[key]
 const us=report.cross_market?.series||[],last=us.at(-1)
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
 '<div class="grid">'+chart('ATM IV vs. realized volatility · spreads below',vol,split(),last?'':'<p>Awaiting VM CME Options</p>','wide')+
 chart('Volatility smile · put to call',smiles,{xaxis:{...axis(),title:'Moneyness · K/F',tickvals:buckets.map(Number),tickformat:'.2f'},yaxis:percent()})+
 chart('Term structure · active expiries',terms,{xaxis:{...axis(),title:'Days to expiry'},yaxis:percent(),annotations},'<p class="sub">Hover for expiry month and contract volume.</p>')+
 article('Liquidity & Tradability',`<div class="notice">Tushare daily summaries do not include intraday bid-ask spreads (bid_ask_available: false). Illiquid wings and expiries may reflect stale prices or settlement marks. Confirm executable quotes before trading.</div>`,'wide')+
 chart('Daily option activity',liquidity(rows,true))+
 chart('Strike participation',counts,{yaxis2:right({...axis(),ticksuffix:'%'})})+
 article('Vol-Arb Trading Takeaway',`<p>${esc(report.trading_takeaway)} Positive 95%–105% skew means puts carry higher IV than calls. Match maturities and verify wing liquidity before hedging across venues.</p>`,'wide')+'</div>'
}
function render(preserve=false){
 const x=window.scrollX??0,y=window.scrollY??0
 const scrollers=()=>[...document.querySelectorAll('.scroll,.pills')]
 const offsets=preserve?scrollers().map(el=>el.scrollLeft):[]
 document.querySelectorAll('.js-plotly-plot').forEach(el=>window.Plotly?.purge?.(el))
 plots=[]
 nav.innerHTML=tabs.map((t,i)=>`<button data-tab="${i}" title="${t}" aria-pressed="${tab===i}" class="${tab===i?'selected':''}"><kbd>F${i+1}</kbd>${commands[i]}</button>`).join('')
 main.innerHTML=[matrix,ladderView,futuresView,optionsView][tab]()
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
 const response=await fetch('./data/'+name+'.json')
 if(!response.ok)throw Error(name)
 return response.json()
}
async function init(){
 ;[manifest,futures,options]=await Promise.all(['manifest','futures','options'].map(load))
 keys=Object.keys(manifest.commodities)
 document.querySelector('#fx').textContent=manifest.fx_sources.join(', ')
 if(manifest.vm_coverage.cme_ladder.length)ladder=await load('cme_ladder').catch(()=>null)
 ladder??=await load('cme_ladder.schema_example')
 statusBar()
 render()
 window.addEventListener?.('keydown',e=>{
  if(e.altKey||e.ctrlKey||e.metaKey||e.shiftKey||!/^F[1-4]$/.test(e.key))return
  e.preventDefault()
  tab=Number(e.key.slice(1))-1
  render()
  nav.querySelector?.('.selected')?.focus()
 })
 document.addEventListener('click',e=>{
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
  render()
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

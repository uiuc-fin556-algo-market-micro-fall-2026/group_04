// Run with node tests/portal_smoke.cjs from the repository root.
const fs = require('node:fs')
process.chdir(require('node:path').resolve(__dirname, '..'))
const vm = require('node:vm')
const assert = require('node:assert/strict')
const requests = [], charts = [], events = {}
const main = {addEventListener() {}}
const document = {
  querySelector: selector => selector === 'main' ? main : {scrollIntoView() {}},
  querySelectorAll: () => [],
  addEventListener: (name, callback) => { events[name] = callback }
}
const rendered = []
const Plotly = {
  newPlot(id, traces, layout) {
    rendered.push({traces, layout})
    assert.ok(main.innerHTML.includes('id="'+id+'"'))
    for (const trace of traces) {
      assert.ok(trace.x.length)
      assert.equal(trace.x.length, trace.y.length)
      assert.ok(trace.y.every(v => v === null || Number.isFinite(v)), trace.name)
    }
    charts.push(...traces.map(t => t.name))
  }
}
const fetch = async path => {
  requests.push(path)
  return {ok: true, json: () => JSON.parse(fs.readFileSync('portal/'+path))}
}
vm.runInNewContext(fs.readFileSync('portal/app.js','utf8'), {
  document, fetch, Plotly, window: {Plotly, scrollTo() {}}
})
function click(dataset, cellIndex) {
  charts.length = 0
  rendered.length = 0
  const attributes = Object.keys(dataset).map(key => ({
    name: 'data-' + key.replace(/[A-Z]/g, letter => '-' + letter.toLowerCase()), value: dataset[key]
  }))
  const getAttribute = name => attributes.find(attr => attr.name === name)?.value
  events.click({target: {closest: () => ({dataset, cellIndex, attributes, getAttribute})}})
}
function checkClocks() {
  click({tab: '4'})
  assert.match(main.innerHTML, /08:30 CT US cash open/)
  assert.match(main.innerHTML, /2025-03-17 · 723,022 \/ 811,514/)
  assert.match(main.innerHTML, /2025-02-28 · 29.36 bp · 1,132 contracts/)
  const traces = rendered.flatMap(plot => plot.traces)
  const box = traces.find(trace => trace.type === 'box')
  assert.equal(box.y.length, 20)
  assert.equal(Math.max(...box.y), 29.3612)
  for (const trace of traces) {
    assert.ok(!trace.x.includes('2025-03-09') && !trace.x.includes('2025-02-16'))
  }
  click({lcMetric:'spread_ticks'})
  assert.equal(rendered[0].layout.yaxis.type, 'linear')
  assert.equal(rendered[0].layout.yaxis2.type, 'linear')
  click({lcMode:'roll'})
  assert.match(main.innerHTML, /back month in early February/)
  assert.ok(rendered[0].traces.some(t => t.fill))
  for (const trace of rendered[0].traces) {
    trace.x.forEach((hour,i) => {
      if (hour >= 16 && hour < 17) assert.equal(trace.y[i], null)
    })
    if (trace.fill) assert.ok(Math.max(...trace.x) < 16 || Math.min(...trace.x) >= 17)
    assert.equal(trace.connectgaps, false)
  }
}
function checkDaily(name) {
  const gaps = ['2025-02-17','2025-04-07','2025-04-08','2025-04-09','2025-04-18','2025-04-30']
  const chart = rendered.find(({traces}) => traces.some(t => t.name === name))
  assert.equal(chart.layout.xaxis.type, 'date')
  const trace = chart.traces.find(t => t.name === name)
  assert.equal(trace.connectgaps, false)
  assert.deepEqual(trace.x, chart.traces[0].x)
  assert.equal(trace.x.length, 60)
  for (const date of gaps) assert.equal(trace.y[trace.x.indexOf(date)], null)
}
async function run() {
  await events.DOMContentLoaded()
  assert.match(main.innerHTML, /Trading Signal Matrix/)
  const manifest = JSON.parse(fs.readFileSync('portal/data/manifest.json'))
  click({tab: '1'})
  if (requests.includes('./data/yicheng_study.json') && fs.existsSync('portal/data/yicheng_study.json')) {
    assert.match(main.innerHTML, /Forward-looking · Out-of-sample/i)
    assert.doesNotMatch(main.innerHTML, /daily violins/i)
    assert.match(main.innerHTML, /Micro Gold/)
    assert.match(main.innerHTML, /How to read F2/)
    assert.match(main.innerHTML, /All 21 ladders/)
    assert.doesNotMatch(main.innerHTML, /not captured/)
    assert.ok(charts.includes('Micro Bitcoin · front month'))
    click({yyHours: 'us'})
    assert.doesNotMatch(main.innerHTML, /not captured/)
    click({yyHours: 'whole'})
  }
  if (!manifest.vm_coverage.cme_ladder.length) {
    assert.ok(!requests.includes('./data/cme_ladder.json'))
    assert.match(main.innerHTML, /SCHEMA EXAMPLE/)
    assert.ok(charts.includes('ILS'))
  }
  for (const key of Object.keys(manifest.commodities)) {
    click({tab:'0'})
    click({key}, 0)
    assert.ok(charts.includes('RV20 (right)'))
    assert.equal(charts.includes('Ex-VAT'), key==='copper')
    if (manifest.vm_coverage.cme_futures.includes(key)) {
      checkDaily('CME')
      checkDaily('Volume')
      if (key==='copper') checkDaily('Basis ex-VAT %')
    }
    click({tab:'3'})
    click({pick:key})
    assert.ok(charts.includes('Feb–Apr mean'))
    assert.doesNotMatch(main.innerHTML, /bid_ask_available/)
    assert.match(main.innerHTML, /2\.0%.*4\.25%/)
    if (manifest.vm_coverage.cme_options.includes(key)) checkDaily('CME ATM IV')
  }
  checkClocks()
  console.log('Portal view and trace checks passed')
}
run().catch(error => {console.error(error); process.exitCode=1})

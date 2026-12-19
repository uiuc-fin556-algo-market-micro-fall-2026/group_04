// Run with node tests/portal_smoke.cjs from the repository root.
const fs = require('node:fs')
const vm = require('node:vm')
const assert = require('node:assert/strict')
const requests = [], charts = [], events = {}
const main = {addEventListener() {}}
const document = {
  querySelector: selector => selector === 'main' ? main : {scrollIntoView() {}},
  querySelectorAll: () => [],
  addEventListener: (name, callback) => { events[name] = callback }
}
const Plotly = {
  newPlot(id, traces) {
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
  events.click({target: {closest: () => ({dataset, cellIndex})}})
}
async function run() {
  await events.DOMContentLoaded()
  assert.match(main.innerHTML, /Trading Signal Matrix/)
  const manifest = JSON.parse(fs.readFileSync('portal/data/manifest.json'))
  click({tab: '1'})
  if (!manifest.vm_coverage.cme_ladder.length) {
    assert.ok(!requests.includes('./data/cme_ladder.json'))
    assert.match(main.innerHTML, /AWAITING VM DATA — SCHEMA PREVIEW/)
    assert.ok(charts.includes('ILS'))
  }
  for (const key of Object.keys(manifest.commodities)) {
    click({tab:'0'})
    click({key}, 0)
    assert.ok(charts.includes('RV20 (right)'))
    assert.equal(charts.includes('Ex-VAT'), key==='copper')
    click({tab:'3'})
    click({pick:key})
    assert.ok(charts.includes('Feb–Apr mean'))
    assert.match(main.innerHTML, /bid_ask_available: false/)
  }
  console.log('Portal view and trace checks passed')
}
run().catch(error => {console.error(error); process.exitCode=1})

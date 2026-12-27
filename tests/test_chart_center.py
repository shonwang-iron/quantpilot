"""Check the browser's chart datasets against real local API shapes, using synthetic prices."""
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch

from quantpilot.research import events, tracking, workspace
from tests import test_event_studies as fixtures


@unittest.skipUnless(shutil.which("node"), "前端資料契約測試需要 Node.js")
class ChartCenterTests(unittest.TestCase):
    setUp = fixtures.ResearchTests.setUp
    fixture = fixtures.ResearchTests.fixture
    save = fixtures.ResearchTests.save
    replay = fixtures.ResearchTests.replay

    def test_all_views_and_gaps(self):
        self.save()
        report = self.replay(dict(self.cfg, strategies=["hold", "ma"], mode="split",
                                  train=35, window=10, reserve=10))
        with patch.object(tracking, "clock", return_value=datetime(2026, 12, 23, tzinfo=timezone.utc)):
            forecast = tracking.exchange(self.root, dict(self.req, op="preview", unit="sessions",
                                                          length=5, basis="adjusted"))
        payload = dict(report=report, forecast=forecast, events=events.exchange(self.root, self.req),
                       risk=workspace.quant_view(json.loads(self.path.read_text())))
        check = r"""
const fs=require("fs"),assert=require("assert").strict,vm=require("vm");
for(const name of ["validation","backtest","quant","chartdata"])
  vm.runInThisContext(fs.readFileSync(name+".js","utf8"),{filename:name+".js"});
global.num=String;
global.formatStamp=String;
const {report,forecast,events,risk}=JSON.parse(fs.readFileSync(0,"utf8"));
const item={key:report.config.key,stamp:events.stamp};
const pick=(key,title,pairs,initial)=>initial??pairs[0][0];
const runs=[{key:item.key,stamp:item.stamp,run:report.run,created:report.created}];
function read(path,params){
  if(path==="/api/backtest")return params.op==="list"?runs:report;
  if(path==="/api/tracking")return forecast;
  if(path==="/api/events")return events;
  if(path.startsWith("/api/quant/"))return risk;
  throw Error(path);
}
(async()=>{
  for(let i=1;i<=19;i++){
    const d=await chartData.get(i,item,pick,read);
    assert(d.source&&d.asof&&d.scope&&d.title&&d.rows.length,d.title);
    assert(d.rows.every(r=>r.length===d.headers.length),d.title);
    if(i===7)assert.equal(d.rows[0][0],report.bars[1].date);
    if(i===8||i===9){
      const section=chartData.slice(d,1,4);
      assert.equal(section.rows[0][1],0);
      assert.equal(section.rows.at(-1)[1],100*(d.rows[4][3]/d.rows[1][3]-1));
      assert.equal(d.rows[1][1],null);
    }
    if(i===10){
      assert.equal(d.rows[d.marker][3],0);
      const row=events.windows.find(w=>w.width===d.event.width).rows.find(r=>r.eventId===d.event.id);
      assert.deepEqual(d.rows,row.path);
      assert.equal(d.rows.at(-1)[2],d.event.windowCAR);
      assert.equal(d.rows.at(-1)[4],d.event.postCAR);
      const section=chartData.slice(d,2,d.marker);
      assert.deepEqual(section.rows,d.rows.slice(2,d.marker+1));
      assert.equal(section.marker,d.marker-2);
      assert.equal(chartData.slice(d,0,2).marker,-1);
    }
    if(i===18)assert.equal(d.rows[0][2],report.ranking.rows[0].rank);
    if(i===19){
      assert.equal(d.rows[0][2],1);
      assert.equal(d.rows[0][3],forecast.view.comparison.testOrigins.length);
    }
  }
  for(const key of ["TW-2330","US-AAPL"]){
    assert.equal(validationUI.direction(key,1),key===item.key?"red":"green");
    assert.equal(validationUI.direction(key,-1),key===item.key?"green":"red");
    assert.equal(validationUI.direction(key,0),"neutral");
  }
  const settings={proxy:"TW-0050",window:"20",threshold:"40",heat:"200",term:"months-3",basis:"close"};
  const selected=(k,...args)=>settings[k]??pick(k,...args);
  let request;
  const capture=(path,params)=>{request=params;return read(path,params);};
  const proxy={key:settings.proxy,stamp:item.stamp};
  const controlled=await chartData.get(10,item,selected,capture,{proxies:[proxy]});
  assert.deepEqual(request.proxy,proxy);
  assert.deepEqual([request.threshold,request.heat,controlled.event.width],[40,200,20]);
  await assert.rejects(chartData.get(10,item,selected,read),/產業代理/);
  await chartData.get(11,item,selected,capture);
  assert.deepEqual([request.unit,request.length,request.basis,request.extra],["months",3,"close","none"]);
  await assert.rejects(chartData.get(11,item,pick,read,{study:"gone"}),/封存試算/);
  report.experiment=null;
  await assert.rejects(chartData.get(16,item,pick,read),/切分驗證/);
  events.trace.forEach(r=>r.cycle=null);
  await assert.rejects(chartData.get(9,item,pick,read),/連續三季/);
  await assert.rejects(chartData.get(2,item,pick,read,{run:"wrong"}),/不屬於目前標的/);
  runs[0].stamp="old";
  await assert.rejects(chartData.get(2,item,pick,read),/還沒有保存的回測/);
  runs.length=0;
  await assert.rejects(chartData.get(18,item,pick,read),/還沒有保存的回測/);
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
        result = subprocess.run(["node", "-e", check], cwd=Path(workspace.__file__).parent,
                                input=json.dumps(payload).encode(), capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

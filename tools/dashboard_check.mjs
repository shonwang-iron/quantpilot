// Extends the Phase 3 linked replay with real local HTTP, fixture data and a disposable profile.
import assert from "node:assert/strict";

export async function dashboard({ev,call,until,press,capture}){
  const ready=async()=>{
    await until("$('lk-status').dataset.state!=='loading'");
    assert.equal(await ev("$('lk-status').dataset.state"),"ready",await ev("$('lk-status').textContent"));
  };
  const select=(id,value)=>ev(`$('${id}').value=${JSON.stringify(value)};$('${id}').dispatchEvent(new Event('change'));true`);
  const click=id=>ev("$('"+id+"').click()");
  const visible=()=>ev(`Array.from($('lk-grid').children,n=>[n.dataset.type,n.dataset.width,n.dataset.height,
    n.querySelector("select").value,n.querySelector("small").textContent])`);
  const read=id=>ev("$('"+id+"').textContent");
  const setRange=(a,b)=>ev(`$('lk-from').value='${a}';$('lk-to').value='${b}';$('lk-apply').click()`);
  // DASH-004: actual after-hours release and three syndications on the same session.
  assert.match(await read("ws-coverage"),/原件 3 筆 · 去重 1 組/);
  await select("ws-window","90");
  await ev("document.querySelector('#ws-track .ws-pin:last-child').click()");
  const detail=await read("ws-details");
  assert.match(detail,/盤後/);
  assert.match(detail,/財報申報/);assert.match(detail,/下一可反應日/);
  assert.equal(await ev("document.querySelectorAll('#ws-details a[target=_blank]').length"),4);
  const [,published,reaction]=detail.match(/公布 (\d{4}-\d\d-\d\d).*?下一可反應日 (\d{4}-\d\d-\d\d)/);
  assert.ok(reaction>published);
  await ev("document.querySelector('#ws-details summary').click()");
  assert.match(await read("ws-details"),/後 5 日累計/);
  await capture("workspace-events");
  await press("Escape",27);
  await until("!$('ws-drawer').open");
  await setRange(published,reaction);
  for(const n of ["7","30","90"]){
    await select("ws-window",n);
    assert.match(await read("ws-coverage"),/原件 2 筆 · 去重 1 組/);
    assert.doesNotMatch(await read("ws-missing"),/延後轉載/);
  }
  await click("ws-list");
  assert.match(await read("ws-details"),/五日觀察窗未到期/);
  assert.doesNotMatch(await read("ws-details"),/延後轉載|後 5 日累計/);
  await click("ws-close");
  await select("ws-mode","review");
  assert.match(await read("ws-coverage"),/原件 3 筆 · 去重 1 組/);
  await click("ws-list");
  assert.match(await read("ws-details"),/延後轉載/);
  assert.match(await read("ws-details"),/後 5 日累計/);
  await click("ws-close");
  await select("ws-mode","asof");
  await ev("document.querySelector('.lk-input').focus()");await press("Home",36);
  await until("$('ws-at').textContent.includes('"+published+"')");
  assert.doesNotMatch(await read("ws-cards"),/989,898/);
  await press("End",35);await until("$('ws-cards').textContent.includes('989,898')");
  await click("lk-reset");
  await select("ws-filter","新聞");
  assert.match(await read("ws-count"),/^1 組/);
  await select("ws-filter","全部");
  // DASH-003: remove, add, resize, reorder with real Enter, independent RSI and persist.
  await click("ws-edit");
  await select("ws-template","flow");await click("ws-use");
  await select("ws-kind","rsi");await click("ws-add");
  const rsi="document.querySelector('#lk-grid [data-type=rsi]')";
  await ev(rsi+".querySelector('.ws-actions').children[3].click();"+rsi+".querySelector('.ws-actions').children[1].focus()");
  await press("Enter",13);
  await ev(rsi+".querySelector('select').value='rsi';"+rsi+".querySelector('select').onchange()");
  await select("lk-group","rsi");await select("lk-period","1M");
  const saved=await visible();
  assert.deepEqual(saved[2].slice(0,4),["rsi","2","1","rsi"]);
  await until("!$('ws-save').disabled");
  await click("ws-auto");await click("ws-save");await until("$('ws-message').textContent.includes('已儲存')");
  await capture("workspace-edit");
  await ev("window.beforeReload=true");await call("Page.reload");
  await until("!window.beforeReload && !!document.querySelector('#db-result article')");
  await click("db-linked");await ready();await click("ws-edit");
  await until("!$('ws-load').disabled");
  assert.deepEqual(await visible(),saved);
  assert.equal(await ev("$('ws-auto').checked"),true);
  await click("ws-auto");await click("ws-load");
  await until("$('ws-message').textContent.includes('已讀取')");
  assert.deepEqual(await visible(),saved);
  assert.equal(await ev("$('ws-window').value"),"90");
  // Capture the real export without writing downloads into the user's profile.
  const json=await ev(`(async()=>{
    const create=URL.createObjectURL,click=HTMLAnchorElement.prototype.click;
    let blob;
    try{
      URL.createObjectURL=b=>{blob=b;return create.call(URL,b);};
      HTMLAnchorElement.prototype.click=()=>{};
      $("ws-export").click();
      return JSON.parse(await blob.text());
    }finally{URL.createObjectURL=create;HTMLAnchorElement.prototype.click=click;}
  })()`);
  const upload=doc=>ev(`(()=>{
    const dt=new DataTransfer();
    dt.items.add(new File([JSON.stringify(${JSON.stringify(doc)})],"layout.json",{type:"application/json"}));
    $("ws-file").files=dt.files;return $("ws-file").onchange({target:$("ws-file")});
  })()`);
  await click("ws-use");await upload(json);
  assert.equal(await ev("$('ws-confirm').hidden"),false);
  await click("ws-confirm");assert.deepEqual(await visible(),saved);
  await upload({...json,schemaVersion:999});
  assert.equal(await ev("$('ws-confirm').hidden"),true);assert.deepEqual(await visible(),saved);
  await select("lk-group","A");
  const before=await ev("$('lk-from').value");
  await ev(`(()=>{
    const map=$('ws-map'),rect=map.getBoundingClientRect();
    for(const [type,x] of [["pointerdown",.85],["pointermove",.70],["pointerup",.70]])
      map.dispatchEvent(new PointerEvent(type,{clientX:rect.left+x*rect.width}));
  })()`);
  assert.notEqual(await ev("$('lk-from').value"),before);
  assert.deepEqual((await visible())[2],saved[2]);
  await ev("$('lk-reset').focus()");await press("Enter",13);
  assert.equal(await ev("$('lk-from').value"),before);
  // DASH-005: real ETF and index, in addition to the delayed fetch race in linked_bench.
  await select("lk-key","TW-0050");await ready();
  assert.match(await read("ws-cards"),/0.2%/);
  assert.doesNotMatch(await read("ws-cards"),/估值|989,898/);
  await setRange("2026-06-01","2026-06-29");
  assert.match(await read("ws-cards"),/0.4%/);
  assert.doesNotMatch(await read("ws-cards"),/0.2%/);
  await select("lk-key","TW-IDX.TWII");await ready();
  assert.match(await read("ws-at"),/指數/);
  assert.match(await ev("document.querySelector('#lk-grid h3').textContent"),/點/);
  assert.doesNotMatch(await read("ws-cards"),/989,898|0.4%/);
  await click("lk-back");await until("!!document.querySelector('#db-result article')");
  return {fixture:"workspace-v1",published,reaction,layout:saved,originals:4,types:["股票","ETF","指數"]};
}

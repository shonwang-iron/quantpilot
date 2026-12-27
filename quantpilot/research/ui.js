"use strict";
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="quantpilot-token"]').content;
const labels = {idle:"待命", running:"執行中", done:"已完成", partial:"部分失敗", failed:"失敗", cancelled:"已停止"};
let phase = "idle", busy = false, polling = false, reportItems = [];

function showError(message) {
  $("error").textContent = message || "";
  $("error").hidden = !message;
}
async function request(path, data) {
  const options = data === undefined ? {} : {method:"POST", headers:{"Content-Type":"application/json", "X-Quantpilot-Token":token}, body:JSON.stringify(data)};
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "操作失敗");
  return result;
}
function setControls() {
  const locked = busy || phase === "running";
  $("start").disabled = locked;
  $("online-update").disabled = locked || !$("context-notice").hidden || !researchContext.current();
  document.querySelectorAll(".run").forEach(b=>{b.disabled=locked;});
  $("update").disabled = locked || !reportItems.length;
  $("cancel").disabled = busy || phase !== "running";
  $("query").disabled = locked;
  $("ai").disabled = locked || $("ai").dataset.available !== "true";
  document.querySelectorAll(".approve").forEach(button => { button.disabled = locked || button.dataset.ready !== "true"; });
}
async function action(path, data) {
  if (busy) return;
  busy = true; showError(""); setControls();
  try {
    const startsJob = ["/api/batch","/api/run","/api/retry-source","/api/history/apply"].includes(path);
    if (startsJob) $("log-box").removeAttribute("data-touched");
    await request(path, data);
    if(startsJob) {
      $("progress").hidden=false;
      $("progress").scrollIntoView({block:"nearest"});
    }
    await updateStatus();
    if (path === "/api/approve") await loadReports();
  } catch (error) { showError(error.message); }
  finally { busy = false; setControls(); }
}
async function updateStatus() {
  if (polling || qpService.paused) return;
  polling = true;
  try {
    const status = await request("/api/status");
    if (!qpService.check(status.service, busy || manualBusy || status.phase === "running")) return;
    const previous = phase;
    phase = status.phase;
    $("phase").textContent = labels[phase] || phase;
    $("elapsed").textContent = status.query ? `${status.query} · 已執行 ${status.elapsed.toFixed(1)} 秒` : "尚未執行研究";
    const log = $("log");
    const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
    const content = status.lines.join("\n") || "研究進度會顯示在這裡。";
    if (log.textContent !== content) { log.textContent = content; if (atBottom) log.scrollTop = log.scrollHeight; }
    $("ai").dataset.available = String(status.ai_available);
    if (!status.ai_available) $("ai").checked = false;
    $("ai-note").textContent = status.ai_available ? "已偵測到 API 金鑰。勾選後可能產生費用，並將公開資料傳送至 OpenAI。" : "尚未設定 OPENAI_API_KEY。公開資料研究仍可使用。";
    jobProgress(status);
    if ((revision !== null && revision !== status.revision) || (previous === "running" && phase !== "running")) {
      await loadReports();
    }
    revision=status.revision;
    setControls();
  } finally { polling = false; }
}
function formatStamp(stamp) {
  const iso = `${stamp.slice(0,4)}-${stamp.slice(4,6)}-${stamp.slice(6,8)}T${stamp.slice(9,11)}:${stamp.slice(11,13)}:${stamp.slice(13,15)}Z`;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? stamp : date.toLocaleString("zh-TW");
}
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
async function loadReports() {
  reportItems = await request("/api/reports");
  const prior=researchContext.current();
  if(prior&&!prior.latest&&!location.hash.includes("?")&&pageKey()!=="decision")
    researchContext.choose(prior.key);
  try { watches = await request("/api/watchlist"); }
  catch (error) { showError("無法讀取自選清單。" + error.message); }
  selected = new Set([...selected].filter(code=>watches.includes(code)));
  const pending=$("pending");
  pending.replaceChildren();
  const seen = new Set();
  for (const item of reportItems) {
    if (item.pending && !seen.has(item.key)) {
      seen.add(item.key);
      $("pending-section").hidden = false;
      const block = element("div", undefined, "entry"), detail = element("div");
      detail.append(element("strong", item.key + " · " + item.pending.status), element("p", item.pending.thesis || "", "pending-text"));
      if (item.pending.events.length) detail.append(element("small", "L3 事件：" + item.pending.events.join("、")));
      const button = element("button", "查看證據與審核", "secondary");
      button.addEventListener("click", () => decisionPage.open(item));
      block.append(detail, button); pending.append(block);
    }
  }
  renderDesk();
  setControls();
}
let target = null, digest = "", manualBusy = false;
let presets = {}, draftWritten = false;
const draftKey = item => storageKey("qp:draft:v1:" + item.url);
const preferences = modes => storageKey("qp:modes:v1:" + (modes.etf ? "etf" : "stock"));
function readLocal(key) {
  try { return JSON.parse(localStorage.getItem(key)); }
  catch { return null; }
}
function currentOptions() {
  return {mode:$("manual-mode").value, output:$("manual-output").value,
          groups:checked("manual-groups"), topics:checked("manual-topics")};
}
function validOptions(opts, result) {
  return opts && Object.hasOwn(result.presets, opts.mode) &&
    ["text","markdown","json"].includes(opts.output) &&
    ["groups","topics"].every(k => Array.isArray(opts[k]) && opts[k].every(v => Object.hasOwn(result[k], v)));
}
function writeDraft() {
  if (!target) return;
  const opts = currentOptions();
  draftWritten = false;
  try {
    if (opts.groups.length && opts.topics.length) localStorage.setItem(preferences(presets), JSON.stringify(opts));
    const draft = {...opts, question:$("manual-question").value, format:$("manual-format").value,
                   answer:$("manual-answer").value, source:$("manual-source").value, digest};
    localStorage.setItem(draftKey(target), JSON.stringify(draft));
    draftWritten = true;
    $("draft-state").textContent = "草稿已自動儲存於此瀏覽器";
  } catch {
    $("draft-state").textContent = "無法存入瀏覽器，請先備份內容。";
  }
}
function clearDraft() {
  try {
    localStorage.removeItem(draftKey(target));
    $("draft-state").textContent = "此報告沒有草稿";
  } catch { $("draft-state").textContent = "無法清除瀏覽器草稿。"; }
  draftWritten = false;
}
function message(text, error = false) {
  $("manual-message").textContent = text;
  $("manual-message").classList.toggle("error", error);
}
function manualControls() {
  $("manual-options").disabled = manualBusy;
  $("draft-clear").disabled = manualBusy;
  for (const id of ["preview", "close", "source", "answer", "format"]) $("manual-" + id).disabled = manualBusy;
  for (const id of ["save", "copy", "download"]) $("manual-" + id).disabled = manualBusy || !digest;
}
function options(id, labels, selected) {
  const container = $(id);
  container.replaceChildren();
  for (const [key, text] of Object.entries(labels)) {
    const box = element("input"), label = element("label", undefined, "check");
    box.type = "checkbox"; box.value = key; box.checked = selected.includes(key);
    label.append(box, document.createTextNode(text));
    container.append(label);
  }
}
function checked(id) {
  return Array.from($(id).querySelectorAll("input:checked"), box => box.value);
}
function displayManual(result) {
  digest = result.digest;
  $("manual-prompt").value = result.prompt;
  const sources = result.prompt.match(/^\[S\d+\] https?:\/\//gm) || [];
  $("manual-size").textContent = result.prompt.length.toLocaleString() + " 字元 · " + sources.length + " 個來源連結";
  const coverage = $("coverage");
  coverage.replaceChildren();
  for (const check of result.coverage) {
    const row = element("li");
    const state = check.status === "缺少" ? "missing" : check.status === "部分資料" ? "partial" : "";
    row.append(element("span", check.status, state), document.createTextNode(check.name));
    if (check.detail) row.append(element("small", check.detail));
    coverage.append(row);
  }
  const history = $("manual-history");
  $("manual-view").href = target.url + "#manual";
  $("manual-view").hidden = !result.history.length;
  history.replaceChildren();
  if (result.history.length) history.append(compareReplies(result.history));
  if (result.history.length) history.append(element("h3", "已儲存的回覆（未查證，最近 20 筆）"));
  for (const entry of result.history) {
    const item = element("details"), prompt = element("details");
    const date = new Date(entry.saved).toLocaleString("zh-TW");
    prompt.append(element("summary", "查看當時的提示詞"), element("pre", entry.prompt));
    const reply = element("div", undefined, "reply");
    // The server constructs these tags from escaped text, never from user-supplied HTML.
    reply.innerHTML = entry.rendered;
    const raw = element("details");
    raw.append(element("summary", "查看回覆原文"), element("pre", entry.answer));
    item.append(element("summary", date + " · " + (entry.source || "未標示來源")), reply, raw, prompt);
    history.append(item);
  }
}
function canLeave() {
  return !manualBusy && (draftWritten || !$("manual-answer").value.trim() || confirm("草稿尚未保存，確定要捨棄嗎？"));
}
async function openManual(item) {
  if (target?.url === item.url) {
    if(pageKey()!=="assistant"){history.pushState(null,"","#assistant");navigate();}
    researchContext.select(item);
    $("manual").hidden=false;
    $("manual-title").focus();
    return;
  }
  if (!canLeave()) return;
  showError(""); manualBusy = true; manualControls();
  try {
    const report = {key:item.key, stamp:item.stamp};
    let result = await request("/api/manual/preview", report);
    if (!result.presets) throw new Error("研究中心仍在使用舊版服務，請重新啟動服務後重新整理。");
    const draft = readLocal(draftKey(item));
    const saved = draft || readLocal(preferences(result.presets));
    const valid = validOptions(saved, result);
    const question = typeof draft?.question === "string" ? draft.question : "";
    const ready = valid && saved.groups.length && (saved.topics.length || question.trim());
    if (ready) {
      const {mode, groups, topics, output} = saved;
      result = await request("/api/manual/preview", {...report, mode, groups, topics, output, question});
    }
    target = item;
    presets = result.presets;
    $("manual-mode").replaceChildren(...Object.entries(presets).map(([value,p]) => new Option(p.label,value)));
    $("manual-mode").value = valid ? saved.mode : result.mode;
    $("manual-output").value = valid ? saved.output : result.output;
    $("manual-target").textContent = result.heading + " · " + formatStamp(item.stamp);
    options("manual-groups", result.groups, valid ? saved.groups : result.selected);
    options("manual-topics", result.topics, valid ? saved.topics : result.directions);
    $("manual-question").value = question;
    $("manual-format").value = draft?.format || result.output;
    $("manual-source").value = draft?.source || "";
    $("manual-answer").value = draft?.answer || "";
    draftWritten = Boolean(draft);
    $("draft-state").textContent = draft ? "已還原這份報告的草稿" : "此報告沒有草稿";
    displayManual(result); message("");
    if (draft && (!ready || draft.digest !== result.digest)) invalidate();
    if(pageKey()!=="assistant"){history.pushState(null,"","#assistant");navigate();}
    researchContext.select(item);
    $("manual").hidden = false;
    $("manual-title").focus({preventScroll:true});
    $("manual").scrollIntoView({block:"start"});
  } catch (error) { showError(error.message); $("error").scrollIntoView(); }
  finally { manualBusy = false; manualControls(); }
}
async function submitManual(save) {
  if (manualBusy || !target) return;
  const data = {key:target.key, stamp:target.stamp, question:$("manual-question").value, ...currentOptions()};
  if (save) {
    data.answer = $("manual-answer").value;
    data.source = $("manual-source").value;
    data.format = $("manual-format").value;
    data.digest = digest;
    if (!data.answer.trim()) { message("請先貼上 AI 回覆。", true); return; }
  }
  manualBusy = true; manualControls();
  try {
    const result = await request(save ? "/api/manual/save" : "/api/manual/preview", data);
    displayManual(result);
    if (save) {
      $("manual-answer").value = "";
      clearDraft();
      message("已儲存至 " + target.key + "，可在上方展開回覆或重新開啟報告。");
      await loadReports().catch(error => showError(error.message));
    } else {
      writeDraft();
      message("提示詞已更新。");
    }
  } catch (error) { message(error.message, true); }
  finally { manualBusy = false; manualControls(); }
}
function invalidate() {
  digest = ""; $("manual-prompt").value = ""; $("manual-size").textContent = "";
  message("請重新產生提示詞，確認分析方向與貼回的結果相符。"); manualControls();
}
$("manual-options").addEventListener("input", event => {
  if (event.target === $("manual-mode")) {
    const preset = presets[event.target.value];
    if (event.target.value !== "custom") {
      for (const type of ["groups","topics"]) {
        $("manual-" + type).querySelectorAll("input").forEach(box => { box.checked = preset[type].includes(box.value); });
      }
    }
  } else if (event.target.type === "checkbox") {
    $("manual-mode").value = "custom";
  } else if (event.target === $("manual-output") && !$("manual-answer").value) {
    $("manual-format").value = event.target.value;
  }
  invalidate(); writeDraft();
});
for (const id of ["source","format","answer"]) $("manual-" + id).addEventListener("input", writeDraft);
$("draft-clear").addEventListener("click", () => {
  if (!confirm("清除這份報告的問題、來源與回覆草稿？已存入報告的回覆會保留。")) return;
  for (const id of ["question","source","answer"]) $("manual-" + id).value = "";
  $("manual-format").value = $("manual-output").value;
  clearDraft(); invalidate();
});
$("manual-preview").addEventListener("click", () => submitManual(false));
$("manual-save").addEventListener("click", () => submitManual(true));
$("manual-copy").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText($("manual-prompt").value);
    message("已複製，請貼到外部 AI。");
  } catch {
    $("manual-prompt").select();
    message("已選取提示詞，請按 Ctrl+C 複製。");
  }
});
$("manual-download").addEventListener("click", () => {
  const link = element("a");
  link.href = URL.createObjectURL(new Blob([$("manual-prompt").value], {type:"text/plain;charset=utf-8"}));
  link.download = target.key + "-" + target.stamp + ".txt";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 2000);
});
$("manual-close").addEventListener("click", () => {
  if (!canLeave()) return;
  $("manual-answer").value = ""; target = null; $("manual").hidden = true;
  $("reports").scrollIntoView();
});
window.addEventListener("beforeunload", event => {
  if (!draftWritten && $("manual-answer").value.trim()) { event.preventDefault(); event.returnValue = true; }
});
$("research-form").addEventListener("submit", event => {
  event.preventDefault();
  const query = $("query").value.trim();
  if (query) action("/api/run", {query, ai:$("ai").checked, scoreMonths:Number($("score-months").value)||null});
});
$("update").addEventListener("click", () => action("/api/run", {query:"更新研究", ai:$("ai").checked, scoreMonths:Number($("score-months").value)||null}));
$("cancel").addEventListener("click", () => action("/api/cancel", {}));
$("refresh").addEventListener("click", () => loadReports().catch(error => showError(error.message)));
function initMaintenance(){
  const box=$("release-health"),refresh=$("release-refresh"),backup=$("release-backup");
  const build=$("release-build"),catalog=$("release-catalog");
  async function inspect(save=false){
    if(refresh.disabled)return;
    if(save&&!confirm("建立完整的本機研究資料庫備份？包含模擬紀錄與研究資料，不包含獨立報告檔案。"))return;
    backup.disabled=refresh.disabled=true;
    catalog.textContent=save?"正在備份並核對完整性…":"正在檢查…";
    try{
      const info=await request("/api/version");
      build.textContent="v"+info.version+" · Git "+info.commit+" · 啟動 "+info.build+" · 磁碟 "+(info.diskBuild||"無法讀取")+
        (info.changed?" · 請於閒置時重新啟動服務":" · 建置一致");
      build.className=info.changed?"quality-warn":"";
      const db=await request("/api/catalog",save?{op:"backup",confirm:true}:{op:"status"});
      catalog.textContent=(db.current==null?"尚未建立資料庫":"資料庫 v"+db.current)+
        (db.pending?" · 首次寫入前將自動備份並升級至 v"+db.target:"")+
        (db.saved?" · 已完成備份與校驗 "+db.saved:db.latest?" · 最近備份 "+db.latest:" · 尚無備份");
      backup.disabled=db.current==null;
    }catch(e){catalog.textContent=e.message;}
    finally{refresh.disabled=false;}
  }
  box.ontoggle=()=>{if(box.open)inspect();};
  refresh.onclick=()=>inspect();
  backup.onclick=()=>inspect(true);
}
initMaintenance();
if(environmentId!=="original"){
  $("active-environment").hidden=false;
  $("active-environment").textContent="目前使用還原環境 "+environmentId.slice(0,8)+"。新增紀錄保存在此環境，可至資料管理中心切回原環境。";
}
initDesk();
qpService.loaded();
updateStatus().then(loadReports).catch(error => showError(error.message));
setInterval(() => updateStatus().catch(error => showError("連線中斷：" + error.message)), 1500);

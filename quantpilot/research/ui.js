"use strict";
const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="quantpilot-token"]').content;
const labels = {idle:"待命", running:"執行中", done:"已完成", failed:"失敗", cancelled:"已停止"};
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
    await request(path, data);
    await updateStatus();
    if (path === "/api/approve") await loadReports();
  } catch (error) { showError(error.message); }
  finally { busy = false; setControls(); }
}
async function updateStatus() {
  if (polling) return;
  polling = true;
  try {
    const status = await request("/api/status");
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
    if (previous === "running" && phase !== "running") await loadReports();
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
  const container = $("reports"), pending = $("pending");
  container.replaceChildren(); pending.replaceChildren();
  $("pending-section").hidden = true;
  if (!reportItems.length) container.append(element("p", "目前沒有研究報告。", "muted"));
  const seen = new Set();
  for (const item of reportItems) {
    const row = element("div", undefined, "entry"), info = element("div");
    info.append(element("strong", item.key), element("small", formatStamp(item.stamp)));
    const link = element("a", "開啟報告", "button");
    link.href = item.url; link.target = "_blank"; link.rel = "noopener";
    row.append(info, link); container.append(row);
    if (item.pending && !seen.has(item.key)) {
      seen.add(item.key);
      $("pending-section").hidden = false;
      const block = element("div", undefined, "entry"), detail = element("div");
      detail.append(element("strong", item.key + " · " + item.pending.status), element("p", item.pending.thesis || "", "pending-text"));
      if (item.pending.events.length) detail.append(element("small", "L3 事件：" + item.pending.events.join("、")));
      const button = element("button", "確認論點", "approve");
      button.disabled = item.pending.status !== "待使用者確認";
      button.dataset.ready = String(!button.disabled);
      button.addEventListener("click", () => {
        if (confirm("確認已閱讀研究與補充資料，並將此論點設為本機正式論點？")) action("/api/approve", {key:item.key, id:item.pending.id});
      });
      block.append(detail, button); pending.append(block);
    }
  }
  setControls();
}
$("research-form").addEventListener("submit", event => {
  event.preventDefault();
  const query = $("query").value.trim();
  if (query) action("/api/run", {query, ai:$("ai").checked});
});
$("update").addEventListener("click", () => action("/api/run", {query:"更新研究", ai:$("ai").checked}));
$("cancel").addEventListener("click", () => action("/api/cancel", {}));
$("refresh").addEventListener("click", () => loadReports().catch(error => showError(error.message)));
updateStatus().then(loadReports).catch(error => showError(error.message));
setInterval(() => updateStatus().catch(error => showError("連線中斷：" + error.message)), 1500);

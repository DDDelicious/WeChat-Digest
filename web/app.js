"use strict";

const $ = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="digest-token"]').content;
const form = $("query-form");
const state = { accounts: [], query: null, cursor: null, shown: 0, lastDate: "", request: 0, controller: null, busy: false };

function beijingInput(milliseconds) {
  return new Date(milliseconds + 8 * 3600_000).toISOString().slice(0, 19);
}

function preset(kind) {
  const date = beijingInput(Date.now()).slice(0, 10);
  const midnight = Date.parse(`${date}T00:00:00+08:00`);
  const day = 86400_000;
  $("start").value = beijingInput(midnight - (kind === "week" ? 6 * day : kind === "yesterday" ? day : 0));
  $("end").value = beijingInput(midnight + (kind === "yesterday" ? 0 : day));
  for (const button of document.querySelectorAll("[data-range]")) {
    button.setAttribute("aria-pressed", String(button.dataset.range === kind));
  }
}

async function api(path, signal) {
  const response = await fetch(path, { headers: { "X-Digest-Token": token }, cache: "no-store", signal });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "本地查询失败，请重试。");
  return data;
}

function busy(value) {
  state.busy = value;
  $("submit").disabled = value;
  $("submit").firstChild.textContent = value ? "正在查询… " : "查看简报 ";
  $("load-more").disabled = value;
  $("results").setAttribute("aria-busy", String(value));
}

function invalidate() {
  state.request += 1;
  state.controller?.abort();
  state.query = null;
  state.cursor = null;
  $("load-more").hidden = true;
  $("auto-brief").hidden = $("originals").hidden = $("digest-result").hidden = true;
  $("auto-brief").replaceChildren();
  $("brief-back").hidden = true;
  $("digest-status").textContent = "";
  $("results-title").textContent = "请选择范围";
  $("range-caption").textContent = $("shown-count").textContent = "";
  $("notice").textContent = "筛选条件已修改，请点击查看简报。";
  document.dispatchEvent(new Event("digest-selection-change"));
  busy(false);
}

function selectedMode() {
  return form.querySelector('input[name="mode"]:checked').value;
}

function updateConversationMode() {
  const single = selectedMode() === "conversation";
  $("conversation-field").hidden = !single;
  $("conversation").disabled = !single;
  $("conversation").required = single;
}

function updateConversations(preferred = "") {
  const account = state.accounts.find((item) => item.id === $("account").value);
  $("conversation").replaceChildren(new Option("请选择会话", ""));
  for (const item of account?.conversations || []) {
    $("conversation").add(new Option(`${item.title} · ${item.total} 条`, item.conversation));
  }
  if (account?.conversations.some((item) => item.conversation === preferred)) $("conversation").value = preferred;
  else if (account?.conversations.length === 1) $("conversation").value = account.conversations[0].conversation;
  updateConversationMode();
}

function setEmpty(title, copy) {
  $("empty-title").textContent = title;
  $("empty-copy").textContent = copy;
  $("empty").hidden = false;
}

function appendMessages(messages) {
  const fragment = document.createDocumentFragment();
  for (const item of messages) {
    const date = item.sent_at_text.slice(0, 10);
    if (date !== state.lastDate) {
      const heading = document.createElement("h3");
      heading.className = "date-divider";
      heading.textContent = date;
      fragment.append(heading);
      state.lastDate = date;
    }
    const article = document.createElement("article");
    article.className = "message";
    const meta = document.createElement("div");
    meta.className = "message-meta";
    const sender = document.createElement("span");
    sender.className = "sender";
    sender.textContent = item.is_self ? "我" : ["resolved", "system"].includes(item.sender_status) ? item.sender : "发送者未解析";
    const conversation = document.createElement("span");
    conversation.textContent = item.conversation_title;
    const time = document.createElement("time");
    time.dateTime = item.sent_at_text;
    time.textContent = item.sent_at_text.slice(11, 19);
    meta.append(sender, conversation, time);
    const body = document.createElement("p");
    body.className = "message-body";
    // Chat messages and names are untrusted text, never HTML.
    body.textContent = item.content;
    article.append(meta, body);
    if (![1, 10000].includes(item.kind)) {
      const kind = document.createElement("span");
      kind.className = "message-kind";
      kind.textContent = "媒体内容尚未解析";
      article.append(kind);
    }
    fragment.append(article);
  }
  $("message-list").append(fragment);
}

function currentSelection() {
  return { account: $("account").value, mode: selectedMode(),
    conversation: selectedMode() === "conversation" ? $("conversation").value : "",
    start: $("start").value, end: $("end").value };
}

async function runQuery(append = false) {
  if (append && (!state.query || !state.cursor || state.busy)) return;
  if (!append && !form.reportValidity()) return;
  const query = append ? state.query : { ...currentSelection(), limit: "50" };
  state.controller?.abort();
  const controller = new AbortController();
  state.controller = controller;
  const request = ++state.request;
  const params = new URLSearchParams(query);
  if (append) params.set("cursor", state.cursor);
  $("error").hidden = true;
  $("empty").hidden = true;
  $("notice").textContent = "正在读取本地消息…";
  busy(true);
  if (!append) {
    $("auto-brief").hidden = $("originals").hidden = $("digest-result").hidden = true;
    $("auto-brief").replaceChildren();
    $("brief-back").hidden = true;
    $("originals").open = false;
    state.query = query;
    state.cursor = null;
    state.shown = 0;
    state.lastDate = "";
    $("message-list").replaceChildren();
    $("results-title").textContent = "正在查询";
    $("shown-count").textContent = "";
    $("range-caption").textContent = "";
    $("load-more").hidden = true;
  }
  try {
    const data = await api(`/api/messages?${params}`, controller.signal);
    if (request !== state.request) return;
    appendMessages(data.messages);
    state.shown += data.messages.length;
    state.cursor = data.next_cursor;
    $("originals").hidden = !data.total;
    $("raw-label").textContent = `查看查询原文 · 已加载 ${state.shown} / ${data.total} 条`;
    if (append) { $("notice").textContent = ""; return; }
    $("results-title").textContent = data.total ? "正在提取重点…" : "暂无消息";
    const account = state.accounts.find((item) => item.id === query.account);
    const scope = query.mode === "all" ? "全部已采集会话" : account?.conversations.find((item) => item.conversation === query.conversation)?.title;
    const end = Date.parse(data.range.end_exclusive);
    const days = data.range.start.includes("T00:00:00") && data.range.end_exclusive.includes("T00:00:00");
    const interval = days ? data.range.start.slice(0, 10) + " 至 " + beijingInput(end - 1000).slice(0, 10)
      : data.range.start.slice(0,19).replace("T"," ") + " 至 " + data.range.end_exclusive.slice(0,19).replace("T"," ") + "（不含）";
    $("range-caption").textContent = [account?.label, scope, interval].filter(Boolean).join("  ·  ");
    $("notice").textContent = "";
    $("load-more").hidden = !state.cursor;
    if (data.total) {
      const { limit, ...selection } = query;
      try {
        const response = await fetch("/api/brief", { method: "POST", signal: controller.signal,
          headers: { "Content-Type": "application/json", "X-Digest-Token": token },
          body: JSON.stringify({ selection }) });
        const report = await response.json();
        if (request !== state.request) return;
        if (!response.ok) throw new Error(report.error || "请稍后重试");
        $("results-title").textContent = `${report.brief.items.length} 条重点`;
        $("shown-count").textContent = `${report.brief.conversations} 个会话 · ${report.message_count} 条消息`;
        document.dispatchEvent(new CustomEvent("brief-ready", { detail: report }));
      } catch (error) {
        if (request !== state.request) return;
        $("results-title").textContent = "简报暂不可用";
        $("notice").textContent = error.message + " 仍可展开查询原文。";
      }
    }
    if (!data.total) setEmpty("这个范围内没有已采集消息", "可以扩大时间范围；尚未采集的会话，需要先在采集器中启用。");
  } catch (error) {
    if (error.name === "AbortError" || request !== state.request) return;
    state.cursor = null;
    $("load-more").hidden = true;
    $("notice").textContent = "";
    $("error").textContent = error.message;
    $("error").hidden = false;
    if (!append) $("results-title").textContent = "本次查询未完成";
  } finally {
    if (request === state.request) busy(false);
  }
}

async function loadCatalog() {
  invalidate();
  $("refresh").disabled = true;
  $("filter-fields").disabled = true;
  $("error").hidden = true;
  $("notice").textContent = "正在读取本地采集记录…";
  const previous = $("account").value;
  const previousConversation = $("conversation").value;
  try {
    const data = await api("/api/catalog");
    state.accounts = data.accounts;
    $("stored-count").textContent = data.accounts.reduce((sum, account) => sum + account.total, 0).toLocaleString("zh-CN");
    $("account").replaceChildren(new Option("请选择本地账号", ""));
    for (const account of data.accounts) $("account").add(new Option(`${account.label} · ${account.conversations.length} 个会话`, account.id));
    if (data.accounts.some((account) => account.id === previous)) $("account").value = previous;
    else if (data.accounts.length === 1) $("account").value = data.accounts[0].id;
    updateConversations(previousConversation);
    $("filter-fields").disabled = !data.accounts.length;
    const latest = data.latest_attempt;
    const statuses = { ok: "成功", failed: "失败", source_incomplete: "来源记录未全部出现" };
    $("collection-status").textContent = latest ? `最近一次会话采集：${beijingInput(Date.parse(latest.checked_at)).replace("T", " ")} · ${statuses[latest.status] || latest.status}` : "尚无采集状态";
    $("notice").textContent = "";
    if (!data.accounts.length) {
      $("message-list").replaceChildren();
      $("results-title").textContent = "等待采集消息";
      $("shown-count").textContent = "";
      $("range-caption").textContent = "";
      setEmpty("还没有已采集的消息", document.body.dataset.localStore ?
        "所选消息库为空，请在数据源更新后刷新。" : "展开上方设置，保存采集范围并点击「采集一轮」。");
    } else if ($("account").value) await runQuery();
    else $("notice").textContent = "请选择一个账号；不同账号的消息分别查询。";
  } catch (error) {
    $("notice").textContent = "";
    $("error").textContent = error.message;
    $("error").hidden = false;
  } finally {
    $("refresh").disabled = false;
    document.dispatchEvent(new Event("digest-data-refresh"));
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  await runQuery();
  if (window.matchMedia?.("(max-width: 760px)").matches) $("results").focus();
});
form.addEventListener("input", invalidate);
$("account").addEventListener("change", () => { updateConversations(); invalidate(); });
for (const input of form.querySelectorAll('input[name="mode"]')) input.addEventListener("change", updateConversationMode);
for (const button of document.querySelectorAll("[data-range]")) {
  button.addEventListener("click", () => { preset(button.dataset.range); invalidate(); });
}
for (const id of ["start", "end"]) $(id).addEventListener("input", () => {
  for (const button of document.querySelectorAll("[data-range]")) button.setAttribute("aria-pressed", "false");
});
$("refresh").addEventListener("click", loadCatalog);

if (document.body.dataset.previews) {
  const note = $("preview-status");
  const list = $("preview-rows");
  const refresh = $("preview-refresh");
  $("preview-panel").hidden = false;
  refresh.onclick = async () => {
    refresh.disabled = true;
    try { await loadCatalog(); } finally { refresh.disabled = false; }
  };
  function displayRegions(data) {
    list.hidden = false;
    const active = data.regions.filter(r => r.state === "active").length;
    note.textContent = `监测中 ${active}/${data.regions.length} · 本次保存 ${data.changes} 条 · 首次预览不入库`;
    list.replaceChildren(...data.regions.map((region, index) => {
      const li = document.createElement("li");
      li.dataset.state = region.state;
      const title = document.createElement("strong");
      title.textContent = `选区 ${index + 1}`;
      const summary = document.createElement("span");
      summary.textContent = region.status;
      const count = document.createElement("small");
      const last = region.last_change ? " · 最近 " + beijingInput(region.last_change).slice(11, 19) : "";
      count.textContent = `已保存 ${region.changes} 条${last}`;
      li.append(title, summary, count);
      return li;
    }));
  }
  async function updatePreviewStatus() {
    try {
      const data = await api("/api/preview-status");
      list.hidden = true;
      if (data.regions && !data.error) displayRegions(data);
      else note.textContent = data.error || (data.changes
        ? `本次新增或更新 ${data.changes} 条预览，点击刷新查看。免打扰、隐藏和合并通知可能遗漏。`
        : "等待新的微信系统通知。尚未识别预览，不能据此判断没有新消息。");
    } catch {
      list.hidden = true;
      note.textContent = "通知工作台连接中断，请检查启动窗口。";
    }
    setTimeout(updatePreviewStatus, 2500);
  }
  updatePreviewStatus();
}
$("load-more").addEventListener("click", () => runQuery(true));
preset("week");
loadCatalog();

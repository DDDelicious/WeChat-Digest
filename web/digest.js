"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const token = document.querySelector('meta[name="digest-token"]').content;
  let plan = null, running = false, generation = 0;
  async function request(path, value) {
    const response = await fetch(path, { method: value ? "POST" : "GET", cache: "no-store",
      headers: { "X-Digest-Token": token, ...(value ? { "Content-Type": "application/json" } : {}) },
      ...(value ? { body: JSON.stringify(value) } : {}) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "操作失败，请重试。");
    return data;
  }
  const status = (text) => { el("digest-status").textContent = text; };
  function modeFields() {
    const enabled = el("model-mode").value === "model";
    el("model-fields").hidden = !enabled;
    el("model-url").required = enabled;
    el("model-name").required = enabled;
  }
  function showSettings(data) {
    el("model-mode").value = data.mode;
    el("model-url").value = data.base_url;
    el("model-name").value = data.model;
    el("model-key").value = "";
    el("model-clear-key").checked = false;
    el("model-key-status").textContent = data.has_api_key ? "已保存密钥；页面不会读取其内容。" : "尚未保存密钥。本机服务可不填。";
    el("model-label").textContent = data.mode === "offline" ? "本地规则简报，无需 API" : `模型摘要 · ${data.model}`;
    el("digest-prepare").textContent = data.mode === "offline" ? "准备保存规则简报" : "准备生成模型摘要";
    modeFields();
  }
  function clearPlan() {
    generation += 1;
    plan = null;
    el("digest-preview").hidden = true;
    el("digest-consent").checked = false;
  }
  el("model-mode").addEventListener("change", modeFields);
  el("model-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    el("model-save").disabled = true;
    try {
      const data = await request("/api/model/settings", { mode: el("model-mode").value,
        base_url: el("model-url").value, model: el("model-name").value,
        api_key: el("model-key").value, clear_key: el("model-clear-key").checked });
      showSettings(data); clearPlan();
      el("model-status").textContent = "设置已保存在本机。请重新准备本次摘要。";
    } catch (error) { el("model-status").textContent = error.message; }
    finally { el("model-save").disabled = false; el("model-key").value = ""; }
  });
  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  }
  const labels = { urgent: "截止与紧急", change: "安排变更", todo: "待办线索",
    uncertain: "待确认", decision: "通知与结论", other: "讨论要点" };

  function entry(row, result) {
    const article = node("article", undefined, "digest-item");
    const source = result.sources[row.evidence.at(-1)];
    const title = node("p", row.text);
    if (["todo", "urgent"].includes(row.kind)) {
      const check = node("input");
      check.type = "checkbox";
      check.setAttribute("aria-label", "标记已处理：" + row.text);
      const id = "handled:" + result.account + ":" + row.key;
      try { check.checked = localStorage.getItem(id) === "1"; } catch {}
      article.classList.toggle("handled", check.checked);
      check.onchange = () => {
        article.classList.toggle("handled", check.checked);
        try { if (check.checked) localStorage.setItem(id, "1"); else localStorage.removeItem(id); }
        catch { status("无法保存勾选状态，仅本次页面有效。"); }
      };
      title.prepend(check);
    }
    const details = node("details");
    details.append(node("summary", `${source.conversation_title} · ${source.sent_at_text.slice(5, 16).replace("T", " ")} · ${row.evidence.length} 条依据`));
    details.addEventListener("toggle", () => {
      if (!details.open || details.childElementCount > 1) return;
      for (const ref of row.evidence) {
        const evidence = result.sources[ref];
        const quote = node("blockquote");
        quote.append(node("p", `${evidence.sent_at_text.slice(0, 19).replace("T", " ")} · ${evidence.sender}`, "field-note"), node("p", evidence.content));
        details.append(quote);
      }
    });
    article.append(title, details);
    return article;
  }

  function render(result, target = el("digest-result")) {
    const { items, folded } = result.brief;
    target.replaceChildren();
    if (target.id === "digest-result") {
      const account = state.accounts.find(item => item.id === result.account);
      target.append(node("h3", `${result.mode === "offline" ? "已保存的规则简报" : "模型摘要"} · ${items.length} 条重点`),
        node("p", `${account?.label || "历史账号"} · ${result.range.start.slice(0,16).replace("T", " ")} 至 ${result.range.end_exclusive.slice(0,16).replace("T", " ")}（不含）· ${result.message_count} 条来源`, "field-note"));
      el("auto-brief").hidden = true;
      el("brief-back").hidden = !el("auto-brief").childElementCount;
    }
    const nav = node("div", undefined, "brief-nav");
    const body = node("div");
    target.append(nav, body);
    const sections = [];
    function filter(key, title) {
      const button = node("button", title);
      button.type = "button";
      button.dataset.kind = key;
      button.setAttribute("aria-pressed", String(key === "all"));
      button.onclick = () => {
        for (const tab of nav.children) tab.setAttribute("aria-pressed", String(tab === button));
        for (const section of sections) section.hidden = key !== "all" && key !== section.dataset.kind;
      };
      nav.append(button);
    }
    if (items.length) filter("all", "全部");
    else body.append(node("p", "没有提取到明确事项。可展开原文核对，或尝试模型摘要。"));
    for (const [kind, label] of Object.entries(labels)) {
      const rows = items.filter(row => row.kind === kind);
      if (!rows.length) continue;
      filter(kind, label + " " + rows.length);
      const section = node("section");
      section.dataset.kind = kind;
      section.append(node("h4", label));
      const more = node("button", undefined, "text-button");
      more.type = "button";
      let shown = 0;
      function expand() {
        more.remove();
        for (const row of rows.slice(shown, shown + 4)) section.append(entry(row, result));
        shown += 4;
        if (shown < rows.length) {
          more.textContent = `再看 ${Math.min(4, rows.length - shown)} 条 · 剩余 ${rows.length - shown} 条`;
          section.append(more);
        }
      }
      more.onclick = expand;
      expand();
      sections.push(section);
      body.append(section);
    }
    const note = result.mode === "offline" ? "本地规则筛选，待办不一定由你负责。" : "模型按批提炼，请核对变更和责任人。";
    target.append(node("p", `${note}未引用 ${folded} 条消息，其中 ${result.unparsed_messages} 条媒体未解析。`, "field-note"));
    target.hidden = target.id === "auto-brief" && !el("digest-result").hidden;
    if (target.hidden) el("brief-back").hidden = false;
  }
  document.addEventListener("brief-ready", event => render(event.detail, el("auto-brief")));
  el("brief-back").onclick = () => {
    el("auto-brief").hidden = false;
    el("digest-result").hidden = true;
    el("brief-back").hidden = true;
    status("");
  };
  function showDaily(data, reset) {
    if (reset) {
      el("daily-enabled").checked = data.enabled;
      el("daily-at").value = data.at;
      el("daily-save").disabled = false;
    }
    el("daily-label").textContent = data.enabled ? `每天 ${data.at} · ${data.status}` : data.status;
    el("daily-status").textContent = data.enabled
      ? `${data.status} · 待执行日期 ${data.due}，北京时间 ${data.at}` : data.status;
    if (data.oversized?.length) {
      el("daily-status").textContent += ` · 以下日期超限未生成，请分时段手动整理：${data.oversized.join("、")}`;
    }
    const list = el("daily-reports");
    const previous = list.value;
    list.replaceChildren(...data.reports.map(key => new Option(`${key.slice(0, 10)} · 范围 ${key.slice(11, 17)}`, key)));
    if (data.reports.includes(previous)) list.value = previous;
    if (!list.length) list.add(new Option("暂无日报", ""));
    el("daily-open").disabled = !list.value;
  }
  let loadingDaily = false;
  async function daily(value, reset = false) {
    if (loadingDaily) return;
    loadingDaily = true;
    el("daily-save").disabled = true;
    try { showDaily(await request("/api/daily", value), reset); }
    catch (error) { el("daily-status").textContent = error.message; }
    finally { loadingDaily = false; el("daily-save").disabled = false; }
  }
  el("daily-form").addEventListener("submit", event => {
    event.preventDefault();
    daily({enabled: el("daily-enabled").checked, at: el("daily-at").value}, true);
  });
  el("daily-refresh").addEventListener("click", () => daily(undefined, true));
  el("daily-open").addEventListener("click", async () => {
    try {
      const report = await request("/api/daily/" + encodeURIComponent(el("daily-reports").value));
      if (running) throw new Error("请等待当前生成任务完成。");
      clearPlan();
      render(report);
      status("正在查看历史日报，查询列表仍保留原筛选条件。");
      el("digest-result").focus();
    } catch (error) { el("daily-status").textContent = error.message; }
  });
  daily(undefined, true);
  setInterval(() => { if (!document.hidden && el("daily-panel").open) daily(); }, 30000);

  async function poll(jobId) {
    running = true; el("digest-prepare").disabled = true; el("digest-generate").disabled = true;
    sessionStorage.setItem("digest-job", jobId);
    try {
      for (;;) {
        const job = await request(`/api/digest/job?job_id=${encodeURIComponent(jobId)}`);
        status(`生成进度：${job.completed_batches}/${job.total_batches} 批次`);
        if (job.status === "completed") { render(job.result); el("digest-result").focus(); status("生成完成，结果已保存在本机。可展开原文核对。"); break; }
        if (job.status === "failed") throw new Error(`已完成 ${job.completed_batches}/${job.total_batches} 批次，本次生成失败：${job.error}`);
        await new Promise((resolve) => setTimeout(resolve, 1500));
      }
      sessionStorage.removeItem("digest-job");
    } catch (error) { status(error.message); sessionStorage.removeItem("digest-job"); }
    finally { running = false; el("digest-prepare").disabled = false; el("digest-generate").disabled = false; clearPlan(); }
  }
  el("digest-prepare").addEventListener("click", async () => {
    if (!el("account").value || !document.getElementById("query-form").reportValidity()) { status("请先选择账号、会话和有效的时间范围。"); return; }
    clearPlan();
    const attempt = generation;
    el("digest-prepare").disabled = true; status("正在准备选定时间范围的消息快照…");
    try {
      const prepared = await request("/api/digest/preview", { selection: currentSelection() });
      if (attempt !== generation) { status("范围已变化，请重新准备摘要。"); return; }
      plan = prepared;
      el("digest-preview-text").textContent = `${plan.range.start.replace("T", " ")} 至 ${plan.range.end_exclusive.replace("T", " ")}（不含）。${plan.message_count} 条来源，${plan.text_messages} 条可用文本，${plan.unparsed_messages} 条媒体未解析；预计 ${plan.request_count} 次模型请求。服务：${plan.service}${plan.model ? ` · ${plan.model}` : ""}。使用 ${beijingInput(Date.parse(plan.prepared_at)).replace("T", " ")} 准备的消息快照。`;
      el("digest-consent-label").hidden = !plan.remote;
      el("digest-generate").disabled = !plan.text_messages;
      el("digest-preview").hidden = false;
      status(plan.mode === "offline" ? "保存本地规则简报，不调用模型。" : "请确认服务和范围，再开始生成。请核对变更和责任人。");
    } catch (error) { status(error.message); }
    finally { el("digest-prepare").disabled = false; }
  });
  el("digest-generate").addEventListener("click", async () => {
    if (!plan || (plan.remote && !el("digest-consent").checked)) { status("请先确认发送本次文本到上述外部模型服务。"); return; }
    el("digest-generate").disabled = true;
    try { const job = await request("/api/digest/generate", { plan_id: plan.plan_id, allow_remote: el("digest-consent").checked }); await poll(job.job_id); }
    catch (error) { status(error.message); el("digest-generate").disabled = false; }
  });
  el("query-form").addEventListener("input", clearPlan);
  document.addEventListener("digest-selection-change", clearPlan);
  document.addEventListener("digest-data-refresh", clearPlan);
  request("/api/model/settings").then(showSettings).catch((error) => { el("model-status").textContent = error.message; });
  const previous = sessionStorage.getItem("digest-job");
  if (previous) poll(previous);
})();

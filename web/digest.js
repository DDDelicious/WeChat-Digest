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
  let modelInfo, offer;
  for (const button of document.querySelectorAll("[data-panel]")) {
    button.onclick = () => {
      const field = el(button.dataset.panel);
      document.querySelector(".settings").open = true;
      field.closest("details").open = true;
      field.focus();
      if (field.id === "daily-enabled") daily(undefined, true);
    };
  }
  el("deepseek").onclick = () => {
    if (!modelInfo) return;
    el("model-mode").value = "model";
    el("model-url").value = modelInfo.deepseek_url;
    el("model-name").value = modelInfo.deepseek_model;
    el("model-key").value = "";
    el("model-clear-key").checked = false;
    modeFields();
    el("model-key-status").textContent = modelInfo.deepseek_available
      ? "已检测到本机环境变量，直接保存即可。" : "输入自己的密钥，仅在本次工作台运行期间使用。";
  };
  function showSettings(data) {
    modelInfo = data;
    el("model-shortcut").textContent = data.mode === "model" ? "模型 · " + data.model : "配置 DeepSeek";
    el("model-mode").value = data.mode;
    el("model-url").value = data.base_url;
    el("model-name").value = data.model;
    el("model-key").value = "";
    el("model-clear-key").checked = false;
    el("model-key-status").textContent = data.environment && data.has_api_key ? "使用系统环境变量，密钥不写入项目。" : data.has_api_key ? "密钥仅在本次运行期间有效。" : "本机服务可不填密钥。";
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
      const data = await request("/api/model/settings", { mode: el("model-clear-key").checked ? "offline" : el("model-mode").value,
        base_url: el("model-url").value, model: el("model-name").value,
        api_key: el("model-key").value, clear_key: el("model-clear-key").checked });
      showSettings(data); clearPlan(); daily(undefined, true);
      el("model-status").textContent = "设置已更新。请重新准备摘要，自动外发需另行授权。";
    } catch (error) { el("model-status").textContent = error.message; }
    finally { el("model-save").disabled = false; el("model-key").value = ""; }
  });
  function node(tag, text, className) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (className) element.className = className;
    return element;
  }
  const lanes = {
    priority: ["优先处理", "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18 M12 7v5l3 2"],
    todo: ["待办事项", "M9 5H5v16h14V5h-4 M9 3h6v4H9z M8 13l3 3 5-6"],
    change: ["安排变更", "M3 8h17l-4-4 M21 16H4l4 4"],
    uncertain: ["待确认", "M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-9l-5 3v-3a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2 M10 9a2 2 0 1 1 3 2l-1 1 M12 15h.01"],
    decision: ["通知与结论", "M3 10v5h4l12 4V5L7 10z M7 15l2 5"],
    other: ["讨论要点", "M4 5h16v12H9l-5 3z M8 9h8 M8 13h4"],
    past: ["已过时间", "M4 5v5h5 M4 10a8 8 0 1 1 2 8 M12 8v5h4"],
    done: ["已处理", "M12 3a9 9 0 1 0 9 9 M8 11l4 4 9-10"]
  };
  function icon(path) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const shape = document.createElementNS(svg.namespaceURI, "path");
    shape.setAttribute("d", path);
    svg.append(shape);
    return svg;
  }

  const memory = new Map();
  const storageKey = (account, row) => "handled:" + account + ":" + row.key;
  const actionable = row => ["urgent", "todo"].includes(row.kind) || Boolean(row.due);

  function handled(account, row) {
    const key = storageKey(account, row);
    if (memory.has(key)) return memory.get(key);
    try { return localStorage.getItem(key) === "1"; } catch { return false; }
  }

  function entry(row, result, refresh, now, category, byChat) {
    const article = node("article", undefined, "digest-item");
    const source = result.sources[row.evidence.at(-1)];
    const title = node("p", row.text);
    const done = handled(result.account, row);
    article.dataset.tone = category;
    if (byChat || row.kind === "change" && row.due || row.kind === "urgent" && !row.due) {
      const caption = row.kind === "change" ? "安排变更" : row.kind === "urgent" && !row.due ? "紧急提醒" : lanes[category][0];
      article.append(node("span", caption, "row-tag"));
    }
    if (row.due) {
      const left = Date.parse(row.due) - now;
      const minutes = Math.ceil(left / 60000);
      const remaining = minutes < 60 ? minutes + " 分钟" : Math.floor(minutes / 60) + " 小时 " + minutes % 60 + " 分钟";
      const label = done ? "已处理" : left <= 0 ? "已过时间" : left <= 86400000 ? "还剩 " + remaining : "截止";
      const time = node("time", label + " · " + row.due.slice(0, 16).replace("T", " ") + " 北京时间", "deadline");
      time.dateTime = row.due;
      time.classList.toggle("soon", !done && left > 0 && left <= 86400000);
      article.append(time);
    }
    if (actionable(row)) {
      const check = node("input");
      check.type = "checkbox";
      check.setAttribute("aria-label", "标记已处理：" + row.text);
      const id = storageKey(result.account, row);
      check.checked = done;
      article.classList.toggle("handled", done);
      check.onchange = () => {
        memory.set(id, check.checked);
        try { if (check.checked) localStorage.setItem(id, "1"); else localStorage.removeItem(id); }
        catch { status("无法保存勾选状态，仅本次页面有效。"); }
        refresh(true);
      };
      title.prepend(check);
    }
    const details = node("details");
    const summary = node("summary");
    summary.append(node("span", byChat ? source.sender : source.conversation_title, "origin"),
      node("span", source.sent_at_text.slice(5, 16).replace("T", " ")),
      node("span", row.evidence.length + " 条原文", "refs"));
    details.append(summary);
    details.addEventListener("toggle", () => {
      if (!details.open || details.childElementCount > 1) return;
      const more = node("button", undefined, "text-button");
      more.type = "button";
      let index = 0;
      function appendEvidence() {
        for (const ref of row.evidence.slice(index, index + 20)) {
          const evidence = result.sources[ref];
          const quote = node("blockquote");
          quote.append(node("p", `${evidence.sent_at_text.slice(0, 19).replace("T", " ")} · ${evidence.sender}`, "field-note"), node("p", evidence.content));
          details.insertBefore(quote, more.parentNode ? more : null);
        }
        index += 20;
        if (index >= row.evidence.length) more.remove();
        else {
          more.textContent = "查看更多原文 · 剩余 " + (row.evidence.length - index) + " 条";
          details.append(more);
        }
      }
      more.onclick = appendEvidence;
      appendEvidence();
    });
    article.append(title, details);
    return article;
  }

  // Unreferenced messages remain available even if no keyword matched.
  function remainder(result, items) {
    const used = new Set(items.flatMap(row => row.evidence));
    const records = [];
    for (const [ref, source] of Object.entries(result.sources)) {
      if (used.has(ref)) continue;
      const text = source.content.trim();
      const kind = ![1, 10000].includes(source.kind) ? "媒体消息" :
        /https?:\/\/|\.(?:pdf|docx?|xlsx?|pptx?|zip)\b/i.test(text) ? "链接与资料" :
        /^(?:收到|好的?|明白|了解|谢谢|感谢|辛苦了|OK|[+＋]1|已阅)[呀啊啦呢了哦哈~～!！。，. ]*$/i.test(text) ? "简短回复" : "其他文本";
      records.push({kind, source});
    }
    return records.reverse();
  }

  const compactScreen = window.matchMedia?.("(max-width: 970px)");
  compactScreen?.addEventListener("change", () => {
    for (const id of ["auto-brief", "digest-result"]) {
      const panel = el(id);
      if (!panel.hidden) panel.refreshBrief?.();
    }
  });

  function render(result, target = el("digest-result")) {
    const { items } = result.brief;
    target.replaceChildren();
    if (target.id === "digest-result") {
      const account = state.accounts.find(item => item.id === result.account);
      if (result.coverage === "previews_only") {
        const coverage = result.message_count
          ? "这份日报只包含已保存的预览。连发、遮挡和停机期间的消息可能遗漏。"
          : "当天没有保存预览，无法据此判断微信是否收到新消息。";
        target.append(node("p", coverage, "scope-note"));
      }
      if (result.daily_status) target.append(node("p", "日报" + result.daily_status, "field-note"));
      target.append(node("h3", `${result.mode === "offline" ? "已保存的规则简报" : "模型摘要"} · ${items.length} 条重点`),
        node("p", `${account?.label || "历史账号"} · ${result.range.start.slice(0,16).replace("T", " ")} 至 ${result.range.end_exclusive.slice(0,16).replace("T", " ")}（不含）· ${result.message_count} 条来源`, "field-note"));
      el("auto-brief").hidden = true;
      el("brief-back").hidden = false;
    }
    const tools = node("div", undefined, "board-tools");
    const modes = node("div", undefined, "view-switch");
    const search = node("input");
    search.type = "search";
    search.placeholder = "搜索消息、会话或发送者";
    search.setAttribute("aria-label", search.placeholder);
    const body = node("div", undefined, "board");
    const stats = node("div", undefined, "board-stats");
    const archive = node("div", undefined, "leftovers");
    const remaining = remainder(result, items);
    function showRemaining(term) {
      archive.replaceChildren();
      const parts = new Map();
      for (const {kind, source} of remaining) {
        if (term && ![source.content, source.conversation_title, source.sender].some(v => String(v).toLowerCase().includes(term))) continue;
        if (!parts.has(kind)) parts.set(kind, []);
        parts.get(kind).push(source);
      }
      if (parts.size) archive.append(node("h4", "未列为重点的消息"));
      for (const [title, rows] of parts) {
        const part = node("details");
        part.append(node("summary", title + " · " + rows.length + " 条"));
        const more = node("button", undefined, "text-button");
        more.type = "button";
        let index = 0;
        function show() {
          more.remove();
          for (const source of rows.slice(index, index + 10)) {
            const quote = node("blockquote");
            quote.append(node("p", [source.conversation_title, source.sender, source.sent_at_text.slice(5,16).replace("T"," ")].join(" · "), "field-note"),
              node("p", source.content || "媒体内容暂未解析"));
            part.append(quote);
          }
          index += 10;
          if (index < rows.length) {
            more.textContent = "继续查看 · 剩余 " + (rows.length - index) + " 条";
            part.append(more);
          }
        }
        more.onclick = show;
        part.ontoggle = () => { if (part.open && !index) show(); };
        archive.append(part);
      }
    }
    tools.append(modes, search);
    target.append(tools, stats, body, archive);
    let mode = "category";
    const counts = new Map(), expandedGroups = new Map();
    const groups = new Map();
    for (const [key, title] of [["category","按事项"],["chat","按会话"]]) {
      const button = node("button", title);
      button.type = "button";
      button.dataset.mode = key;
      button.onclick = () => { mode = key; refresh(); };
      modes.append(button);
    }
    search.oninput = () => refresh();
    function refresh(focus = false) {
      const now = Date.now();
      const term = search.value.trim().toLowerCase();
      showRemaining(term);
      const byChat = mode === "chat";
      const buckets = new Map(Object.keys(lanes).map(key => [key, []]));
      for (const row of items) {
        const source = result.sources[row.evidence.at(-1)];
        if (term && ![row.text, source.conversation_title, ...row.evidence.flatMap(ref => [result.sources[ref].sender, result.sources[ref].content])]
          .some(value => String(value).toLowerCase().includes(term))) continue;
        const kind = handled(result.account, row) ? "done" : row.due ?
          (Date.parse(row.due) <= now ? "past" : "priority") : row.kind === "urgent" ? "priority" : row.kind;
        buckets.get(kind).push(row);
      }
      buckets.get("priority").sort((a,b) => (Date.parse(a.due) || Infinity) - (Date.parse(b.due) || Infinity));
      buckets.get("past").sort((a,b) => Date.parse(b.due) - Date.parse(a.due));
      for (const button of modes.children) button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
      groups.clear();
      body.replaceChildren();
      let found = 0;
      for (const [kind, rows] of buckets) {
        for (const row of rows) {
          const source = result.sources[row.evidence.at(-1)];
          const key = byChat ? "chat:" + source.conversation : kind;
          if (!groups.has(key)) groups.set(key, {title: byChat ? source.conversation_title : lanes[kind][0], rows:[]});
          groups.get(key).rows.push({row, kind});
          found++;
        }
      }
      stats.textContent = term ? "匹配 " + found + " 条重点" :
        "优先处理 " + buckets.get("priority").length + " 项  ·  待办 " + buckets.get("todo").length +
        " 项  ·  已处理 " + buckets.get("done").length + " 项";
      if (!found && !archive.childElementCount) {
        body.append(node("p", term ? "没有找到匹配的消息。" : "没有提取到明确事项，可展开查询原文核对。", "empty-board"));
      }
      const columns = [node("div", undefined, "stack"), node("div", undefined, "stack")];
      const split = groups.size > 1 && !compactScreen?.matches;
      if (split) body.append(...columns);
      let order = 0;
      for (const [key, group] of groups) {
        const {title, rows} = group;
        const kind = byChat ? "chat" : key;
        const section = node("section", undefined, "lane");
        section.dataset.kind = kind;
        const head = node("h4");
        const toggle = node("button", undefined, "lane-toggle");
        toggle.type = "button";
        const mark = node("span", undefined, "lane-icon");
        mark.append(icon((lanes[kind] || lanes.other)[1]));
        toggle.append(mark, node("span", title, "lane-title"), node("span", rows.length, "lane-count"));
        head.append(toggle);
        const list = node("div", undefined, "lane-list");
        section.append(head, list);
        const compact = !term && ["past", "done", "decision", "other"].includes(kind) && groups.size > 1;
        const expanded = term ? true : expandedGroups.get(key) ?? !compact;
        toggle.setAttribute("aria-expanded", String(expanded));
        list.hidden = !expanded;
        toggle.onclick = () => {
          list.hidden = !list.hidden;
          expandedGroups.set(key, !list.hidden);
          toggle.setAttribute("aria-expanded", String(!list.hidden));
        };
        let shown = 0;
        const more = node("button", undefined, "text-button");
        more.type = "button";
        function append(limit) {
          more.remove();
          for (const {row, kind} of rows.slice(shown, limit)) list.append(entry(row, result, refresh, now, kind, byChat));
          shown = Math.min(limit, rows.length);
          if (shown < rows.length) {
            more.textContent = "展开更多 · 剩余 " + (rows.length - shown) + " 条";
            list.append(more);
          }
        }
        more.onclick = () => {
          const first = shown;
          counts.set(key, shown + 6);
          append(shown + 6);
          list.querySelectorAll("summary")[first].focus();
        };
        append(counts.get(key) || (groups.size === 1 ? 8 : 3));
        if (split) columns[order % 2].append(section);
        else body.append(section);
        order++;
      }
      if (focus) modes.querySelector('[aria-pressed="true"]').focus({preventScroll:true});
    }
    refresh();
    target.refreshBrief = refresh;
    const note = result.mode === "offline" ? "本地规则筛选，待办不一定由你负责。" : "模型按批提炼，请核对变更和责任人。";
    target.append(node("p", `${note}媒体未解析 ${result.unparsed_messages} 条。`, "field-note"));
    target.hidden = target.id === "auto-brief" && !el("digest-result").hidden;
    if (target.hidden) el("brief-back").hidden = false;
  }
  document.addEventListener("brief-ready", event => render(event.detail, el("auto-brief")));
  el("brief-back").onclick = () => {
    el("auto-brief").refreshBrief?.();
    el("auto-brief").hidden = !el("auto-brief").childElementCount;
    el("digest-result").hidden = true;
    el("brief-back").hidden = true;
    status("");
  };
  function updateTimes() {
    for (const id of ["auto-brief", "digest-result"]) {
      const panel = el(id);
      if (panel.hidden || !panel.querySelector(".deadline") || panel.querySelector("details[open]")) continue;
      const active = panel.contains(document.activeElement);
      if (active) continue;
      panel.refreshBrief?.(active);
    }
  }
  setInterval(() => { if (!document.hidden) updateTimes(); }, 60000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) updateTimes(); });

  function showDaily(data, reset) {
    el("daily-shortcut").textContent = data.enabled ? "日报 · " + data.at : "设置每日简报";
    el("latest-report").hidden = !data.reports.length;
    if (reset) {
      offer = data.offer;
      el("daily-cloud").disabled = !offer;
      el("daily-cloud").checked = Boolean(offer && data.consent && offer.scope === data.consent.scope && offer.revision === data.consent.revision);
      el("daily-permission").textContent = offer ?
        `同意每日及补跑时，将已保存的 ${offer.count} 个指定会话中前一日的文本发送至 ${offer.base_url}（${offer.model}），包括已读消息。请核对会话：${offer.selected.join("、")}。` :
        document.body.dataset.previews ? "通知预览无法核实账号，自动日报仅用本地规则。" :
        "自动外发未开放。请保存固定勾选的会话，并用环境变量配置 DeepSeek Flash。";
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
    const enabled = el("daily-enabled").checked;
    daily({enabled, at: el("daily-at").value, consent: enabled && el("daily-cloud").checked ? offer : null}, true);
  });
  el("latest-report").onclick = () => {
    el("daily-reports").selectedIndex = 0;
    el("daily-open").click();
  };
  document.addEventListener("scope-saved", () => daily(undefined, true));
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
  setInterval(() => { if (!document.hidden) daily(); }, 30000);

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

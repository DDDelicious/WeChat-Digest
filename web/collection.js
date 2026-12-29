"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const local = document.body.dataset.localStore === "true";
  if (local) {
    document.querySelector('[data-panel="source-scan"]').textContent = "日报范围";
    const panel = el("source-scan").closest("details");
    panel.querySelector("summary").textContent = "日报范围设置";
    panel.querySelector(".setup-copy").textContent = "读取所选消息库中的会话。仅影响自动日报，手动查询仍可查看其他会话。";
    panel.querySelector("legend").textContent = "日报会话范围";
    panel.querySelector('[value="selected"]').nextSibling.textContent = " 仅勾选会话";
    el("source-scan").textContent = "读取本地会话";
    el("source-collect").hidden = true;
    el("daily-enabled").closest("details").querySelector(".setup-copy").textContent = document.body.dataset.previews
      ? "只整理已收到的通知预览。同名会话可能混合，日报范围不限制预览采集。"
      : "保持工作台运行。到点读取库中前一天的消息，不会连接微信。消息库需要由其他程序持续更新。";
  }
  const token = document.querySelector('meta[name="digest-token"]').content;
  let catalog = null, plan = null, running = false;
  const inputs = () => [...el("source-list").querySelectorAll('input[type="checkbox"]')];
  const mode = () => document.querySelector('input[name="source-mode"]:checked').value;
  const selected = () => inputs().filter((input) => input.checked).map((input) => input.value).sort();
  const message = (text) => { el("source-status").textContent = text; };
  async function request(path, values) {
    const response = await fetch(path, { method: values ? "POST" : "GET", cache: "no-store",
      headers: { "X-Digest-Token": token, ...(values ? { "Content-Type": "application/json" } : {}) },
      ...(values ? { body: JSON.stringify(values) } : {}) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "操作失败，请重试。");
    return data;
  }
  function sync() {
    const all = mode() === "all";
    for (const input of inputs()) {
      input.disabled = all || running;
      input.checked = all || input.dataset.selected === "true";
    }
    const names = all ? [] : selected();
    const saved = plan && catalog && plan.account === catalog.account && plan.mode === mode()
      && JSON.stringify([...plan.conversations].sort()) === JSON.stringify(names);
    el("source-collect").disabled = running || !saved;
    el("source-save").disabled = running || (!all && !names.length);
    el("source-scan").disabled = running;
    el("source-count").textContent = `${catalog?.conversations.length || 0} 个可识别会话 · ${all ? "全部会话" : `已选 ${names.length} 个`}；搜索只筛选列表，不改变范围。`;
  }
  function render(data) {
    catalog = data.catalog; plan = data.plan;
    el("source-options").hidden = !catalog;
    if (!catalog) return;
    const matches = plan?.account === catalog.account;
    const chosen = new Set(matches ? plan.conversations : ["filehelper"]);
    document.querySelector(`input[name="source-mode"][value="${matches ? plan.mode : "selected"}"]`).checked = true;
    const fragment = document.createDocumentFragment();
    for (const item of catalog.conversations) {
      const label = document.createElement("label");
      label.className = "source-option";
      label.dataset.search = `${item.title} ${item.username}`.toLowerCase();
      const input = document.createElement("input");
      input.type = "checkbox"; input.value = item.username; input.checked = chosen.has(item.username);
      input.dataset.selected = String(input.checked);
      input.addEventListener("change", () => { input.dataset.selected = String(input.checked); sync(); });
      const name = document.createElement("span");
      name.textContent = local ? item.title : `${item.title} · ${item.kind === "group" ? "群聊" : item.kind === "helper" ? "测试会话" : "私聊"}`;
      label.append(input, name); fragment.append(label);
    }
    el("source-list").replaceChildren(fragment);
    el("source-search").value = "";
    sync();
    const warnings = catalog.unresolved_tables + catalog.metadata_warnings;
    message(`扫描完成。${warnings ? `${catalog.unresolved_tables} 个消息表无法识别，${catalog.metadata_warnings} 项元数据读取异常。` : ""}${matches ? "已加载当前账号的范围。" : "请选择并保存当前账号的范围。"}`);
  }
  async function action(operation) {
    running = true; sync();
    message(local ? "正在更新本地范围…" : operation === "scan" ? "正在扫描本机微信，可能需要几十秒…" : operation === "save" ? "正在保存范围…" : "正在采集已保存范围，请保持微信登录…");
    try {
      if (operation === "scan") render(await request("/api/source/scan", {}));
      else if (operation === "save") {
        const data = await request("/api/source/plan", { account: catalog.account, catalog_id: catalog.catalog_id,
          mode: mode(), conversations: mode() === "all" ? [] : selected() });
        plan = data.plan; document.dispatchEvent(new Event("scope-saved"));
        message(local ? "范围已保存。请在每日简报中设置时间并保存。" : "范围已保存。可以采集一轮，或运行 Start-Collector.cmd 持续采集。");
      } else {
        const data = await request("/api/source/collect", {});
        const count = (key) => data.conversations.reduce((sum, item) => sum + (item[key] || 0), 0);
        render(await request("/api/source/status"));
        message(`本轮${data.status === "ok" ? "完成" : "存在异常"}：新增 ${count("inserted")} 条，更新 ${count("updated")} 条。${data.status === "ok" ? "" : "请检查采集日志和会话状态。"}`);
        await loadCatalog();
      }
    } catch (error) { message(error.message); }
    finally { running = false; sync(); }
  }
  el("source-scan").addEventListener("click", () => action("scan"));
  el("source-save").addEventListener("click", () => action("save"));
  el("source-collect").addEventListener("click", () => action("collect"));
  for (const input of document.querySelectorAll('input[name="source-mode"]')) input.addEventListener("change", sync);
  el("source-search").addEventListener("input", () => {
    const search = el("source-search").value.toLowerCase().trim();
    for (const label of el("source-list").children) label.hidden = !label.dataset.search.includes(search);
  });
  request("/api/source/status").then(render).catch((error) => message(error.message));
})();

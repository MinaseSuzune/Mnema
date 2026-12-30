"use strict";

const $ = id => document.getElementById(id);
const dialog = document.querySelector("dialog");
const states = { current: "现行", pending: "待审", rejected: "已拒绝", past: "已替代" };
const size = 15;
let project, statusInfo, asking;
let filter = "all", query = "", page = 1, busy = false;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function api(path, method = "GET", data, signal) {
  const response = await fetch(`/api${path}`, {
    method, signal,
    headers: data ? { "Content-Type": "application/json" } : {},
    body: JSON.stringify(data)
  });
  if (response.status === 204) return;
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(typeof result.detail === "string" ? result.detail : "请求失败，请检查输入。");
    error.status = response.status;
    throw error;
  }
  return result;
}

const path = suffix => `/projects/${project.id}${suffix}`;
const entryPath = entry => path(`/entries/${entry.id}`);

function report(error) {
  const box = dialog.open ? $("error") : $("notice");
  box.classList.add("failure");
  box.textContent = error.message;
  if (project && [404, 409].includes(error.status)) {
    box.append(" 请先复制未保存的内容。", button("重新加载", () => refresh(project.id)));
  } else if (!project && !dialog.open) {
    box.append(button("重试", init));
  }
  box.scrollIntoView({ block: "nearest" });
}

// Keep writes and project switches ordered; questions run independently.
function action(fn) {
  return async event => {
    event?.preventDefault();
    if (busy) return;
    const control = event?.submitter || event?.currentTarget;
    busy = true;
    if (control instanceof HTMLButtonElement) control.disabled = true;
    $("notice").replaceChildren();
    $("notice").classList.remove("failure");
    $("error").replaceChildren();
    try { await fn(); }
    catch (error) { report(error); }
    finally {
      busy = false;
      if (control instanceof HTMLButtonElement && control.isConnected) control.disabled = false;
    }
  };
}

function button(text, fn, style) {
  const node = el("button", text, style);
  node.type = "button";
  node.onclick = action(fn);
  return node;
}

function actions(...nodes) {
  const row = el("div", null, "actions");
  row.append(...nodes);
  return row;
}

function show(title, ...nodes) {
  $("dialog-title").textContent = title;
  $("content").replaceChildren(...nodes);
  $("error").replaceChildren();
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  dialog.querySelector("input:not([readonly]),textarea:not([readonly])")?.focus({ preventScroll: true });
}

$("close").onclick = action(() => dialog.close());
dialog.oncancel = event => { if (busy) event.preventDefault(); };

function formFor(label, submit, ...fields) {
  const form = el("form");
  form.onsubmit = action(submit);
  form.append(...fields, actions(el("button", label, "primary")));
  return form;
}

function field(label, limit, value = "", rows = 0, required = false, locked = false) {
  const wrapper = el("label", label);
  const input = el(rows ? "textarea" : "input");
  if (rows) input.rows = rows;
  input.value = value;
  input.maxLength = limit;
  input.required = required;
  input.readOnly = locked;
  wrapper.append(input);
  return wrapper;
}
const value = field => field.lastElementChild.value;

function resetAnswer() {
  asking?.abort();
  asking = null;
  $("answer").replaceChildren();
  $("send").disabled = false;
  $("send").textContent = statusInfo.llm ? "提问" : "查资料";
}

$("ask").oninput = resetAnswer;
for (const example of $("examples").children) {
  example.onclick = () => {
    if (busy) return;
    resetAnswer();
    $("question").value = example.textContent;
    $("ask").requestSubmit();
  };
}

function resetFilters() {
  query = $("query").value = "";
  filter = "all";
  page = 1;
}

async function refresh(id, message = "") {
  dialog.close();
  resetAnswer();
  const projects = await api("/projects");
  const selected = projects.find(p => p.id === id) || projects.find(p => !p.archived) || projects[0];
  if (selected?.id !== project?.id) {
    resetFilters();
    $("ask").reset();
  }
  project = selected;
  $("examples").hidden = !project?.is_demo;
  if (project) history.replaceState(null, "", `#project-${project.id}`);
  $("projects").replaceChildren();
  $("archived").replaceChildren();
  for (const p of projects) {
    const item = button(p.name, () => refresh(p.id));
    if (p.id === project.id) item.setAttribute("aria-current", "page");
    $(p.archived ? "archived" : "projects").append(item);
  }
  $("archive").hidden = !$("archived").childElementCount;
  $("archive").open = !!project?.archived;
  $("workspace").hidden = $("mcp").hidden = !project;
  $("welcome").hidden = !!project;
  $("notice").textContent = message;
  if (!project) return;
  $("number").textContent = `项目 / ${String(project.id).padStart(3, "0")}${project.archived ? " · 已归档，只读" : ""}`;
  $("name").textContent = project.name;
  $("compose").hidden = project.archived;
  $("manage").textContent = project.archived ? "恢复项目" : "项目设置";
  await list();
}

function editProject(existing) {
  const name = field("项目名称", 80, existing?.name, 0, true);
  const form = formFor(existing ? "保存名称" : "创建项目", async () => {
    const data = { name: value(name).trim() };
    const saved = existing
      ? await api(path(""), "PATCH", { ...data, revision: existing.revision })
      : await api("/projects", "POST", data);
    await refresh(saved.id);
  }, name);
  if (existing) form.lastChild.prepend(button("归档项目", toggleArchive, "danger"));
  show(existing ? "项目设置" : "新建项目", form);
}

function toggleArchive() {
  const verb = project.archived ? "恢复" : "归档";
  show(`${verb}「${project.name}」？`, el("p", project.archived ? "恢复后可继续编辑。" : "归档后只能查看，可随时恢复。"),
    actions(button(`确认${verb}`, async () => {
      await api(path(""), "PATCH", { revision: project.revision, archived: !project.archived });
      await refresh(project.id);
    }, "primary")));
}

$("manage").onclick = action(() => project.archived ? toggleArchive() : editProject(project));
$("start").onclick = $("create").onclick = action(() => editProject());
$("demo").onclick = $("sample").onclick = action(async () => {
  const demo = await api("/demo", "POST");
  await refresh(demo.id, "示例 · 查一次发布流程，审核待审提议后再查一次。");
});
$("refresh").onclick = action(() => refresh(project.id));

function meta(entry) {
  const row = el("div", null, "row");
  const note = entry.kind === "note";
  const date = new Date(entry.updated_at).toLocaleDateString("zh-CN");
  row.append(el("span", note ? "笔记" : states[entry.state], `badge ${note ? "note" : entry.state}`),
    el("small", `#${entry.id} · ${date}`));
  return row;
}

function card(entry, showReason = false) {
  const node = button("", async () => detail(await api(entryPath(entry))), "entry");
  node.append(meta(entry), el("strong", entry.title), el("p", entry.body));
  if (showReason && entry.reason) node.append(el("p", `理由：${entry.reason}`, "reason"));
  if (entry.state === "pending" && entry.replaces) node.append(el("span", "对比新旧版本 →", "compare-link"));
  return node;
}

async function list() {
  const params = new URLSearchParams({ page, size });
  if (query) params.set("q", query);
  if (filter === "note") params.set("kind", "note");
  else if (filter !== "all") {
    params.set("kind", "decision");
    params.set("state", filter);
  }
  const labels = { all: "全部", current: `现行 ${project.current}`, pending: `待审 ${project.pending}`,
    note: `笔记 ${project.notes}`, past: "已替代", rejected: "已拒绝" };
  $("filters").replaceChildren();
  for (const [key, label] of Object.entries(labels)) {
    const tab = button(label, () => { filter = key; page = 1; return list(); });
    if (filter === key) tab.setAttribute("aria-current", "true");
    $("filters").append(tab);
  }
  $("clear").hidden = !query;
  $("entries").replaceChildren(el("p", "正在读取…", "empty"));
  $("total").textContent = "";
  $("prev").hidden = $("next").hidden = true;
  let result;
  try {
    result = await api(path(`/entries?${params}`));
  } catch (error) {
    $("entries").replaceChildren(button("重新读取", list));
    throw error;
  }
  const { items, total } = result;
  const pages = Math.max(1, Math.ceil(total / size));
  if (page > pages) { page = pages; return list(); }
  $("entries").replaceChildren(...items.map(entry => card(entry)));
  if (!total) {
    const hint = query ? "没有匹配内容，试试其他关键词。" : filter === "all" && !project.archived
      ? "项目还是空的。写一条笔记，或提交第一项决策。" : "这里暂无记录。";
    $("entries").append(el("p", hint, "empty"));
  }
  $("total").textContent = `共 ${total} 条 · ${page} / ${pages} 页`;
  $("prev").hidden = page === 1;
  $("next").hidden = page === pages;
}

$("search").onsubmit = action(() => { query = $("query").value.trim(); page = 1; return list(); });
$("clear").onclick = action(() => { query = $("query").value = ""; page = 1; return list(); });
$("prev").onclick = action(() => { page--; return list(); });
$("next").onclick = action(() => { page++; return list(); });

function article(entry) {
  const node = el("article");
  node.append(meta(entry), el("div", entry.body, "text"));
  if (entry.reason) node.append(el("small", "理由"), el("div", entry.reason, "text"));
  if (entry.source) node.append(el("small", "来源"), el("div", entry.source, "text"));
  if (entry.replaces) node.append(button(`查看前一版 #${entry.replaces}`, async () => {
    detail(await api(path(`/entries/${entry.replaces}`)));
  }));
  return node;
}

async function detail(entry) {
  const controls = actions();
  const url = entryPath(entry);
  const sections = [];
  let obsolete = false;
  if (entry.state === "pending" && entry.replaces) {
    const before = await api(path(`/entries/${entry.replaces}`));
    obsolete = before.state !== "current";
    const comparison = el("div", null, "comparison");
    comparison.append(el("strong", obsolete ? `原版本 #${before.id} 已失效` : `现行 #${before.id} · 助手可读`),
      el("div", before.body, "text"));
    if (obsolete) comparison.append(el("p", "已有其他版本生效。请拒绝这份旧提议，再从现行版本发起替代。", "failure"));
    sections.push(comparison, el("strong", "新提议 · 审核通过后助手才可读"));
  }
  if (entry.kind === "decision" && ["past", "current"].includes(entry.state)) {
    controls.append(button("版本历史", async () => {
      const versions = await api(`${url}/history`);
      show(`${entry.title} · 从旧到新`, ...versions.map(article), actions(button("返回详情", () => detail(entry))));
    }));
  }
  if (!project.archived) {
    if (entry.kind === "note") {
      controls.append(button("删除", () => {
        show("删除笔记？", el("p", `「${entry.title}」删除后无法恢复。`), actions(button("取消", () => detail(entry)),
          button("确认删除", async () => {
            await api(`${url}?revision=${entry.revision}`, "DELETE");
            await refresh(project.id, "已删除笔记。");
          }, "danger")));
      }, "danger"), button("编辑笔记", () => editor("note", entry), "primary"));
    } else if (entry.state === "pending") {
      const review = async approve => {
        await api(`${url}/review`, "POST", { revision: entry.revision, approve });
        resetFilters();
        filter = approve ? "current" : "rejected";
        await refresh(project.id, approve ? "审核通过，决策已生效。" : "已拒绝提议。");
        if ($("question").value.trim()) {
          $("send").textContent = "原题重查";
          $("ask").scrollIntoView({ block: "nearest" });
        }
      };
      if (!obsolete) controls.append(button("修改提议", () => editor("decision", entry)));
      controls.append(button("拒绝", () => review(false), "danger"));
      if (!obsolete) controls.append(button("审核通过", () => review(true), "primary"));
    } else if (entry.state === "current") {
      if (statusInfo.llm) controls.append(button("从讨论提取新版本", () => extract(entry)));
      controls.append(button("提议替代", () => editor("decision", { title: entry.title, replaces: entry.id }), "primary"));
    }
  }
  show(entry.title, ...sections, article(entry), controls);
}

function editor(kind, entry = {}, preview = false) {
  const note = kind === "note";
  const editing = !!entry.id;
  const title = field("标题", 120, entry.title, 0, true, !!entry.replaces);
  const body = field(note ? "内容" : "决策内容", 4000, entry.body, 5, true);
  const reason = field("理由（选填）", 1000, entry.reason, 3);
  const locked = !note && (editing || preview);
  const source = field(locked ? "来源原文（只读）" : "来源（选填）", 6000, entry.source, 3, false, locked);
  const form = formFor(editing ? "保存修改" : note ? "保存笔记" : "提交审核", async () => {
    const data = { title: value(title), body: value(body) };
    if (!note) data.reason = value(reason);
    if (note || !editing) data.source = value(source);
    if (editing) await api(entryPath(entry), "PATCH", { ...data, revision: entry.revision });
    else {
      await api(path("/entries"), "POST", { ...data, kind, replaces: entry.replaces });
      resetFilters();
      filter = note ? "note" : "pending";
    }
    await refresh(project.id, editing ? "修改已保存。" : note ? "笔记已保存。" : "已提交，等待审核。");
  }, title, body, ...(note ? [] : [reason]), source);
  if (entry.replaces) form.prepend(el("p", `替代 #${entry.replaces}，标题不可更改。审核通过前，原决策仍有效。`));
  show(preview ? "提取预览 · 核对后提交" : note ? (editing ? "编辑笔记" : "写笔记")
    : editing ? "修改提议" : entry.replaces ? "提议替代" : "提出决策", form);
}

$("note").onclick = action(() => editor("note"));
$("propose").onclick = action(() => editor("decision"));
$("extract").onclick = action(() => extract());
function extract(previous) {
  if (!statusInfo?.llm) {
    show("AI 提取未启用", el("p", "尚未配置语言模型。可以手动填写决策和来源。"),
      actions(button("手动提决策", () => editor("decision"), "primary")));
    return;
  }
  const source = field("讨论原文（最多 2600 字）", 2600, "", 9, true);
  const hint = el("p", "原文会发送给已配置的模型。预览不会直接写入项目。");
  show("AI 提取", hint, formFor("提取预览", async () => {
    const text = value(source);
    hint.textContent = "正在提取…";
    source.lastChild.readOnly = true;
    try {
      const draft = await api(path("/extract"), "POST", { text });
      if (previous) {
        draft.title = previous.title;
        draft.replaces = previous.id;
      }
      editor("decision", { ...draft, source: text }, true);
    } finally {
      source.lastChild.readOnly = false;
      hint.textContent = "预览不会直接写入项目。";
    }
  }, source));
}

$("ask").onsubmit = async event => {
  event.preventDefault();
  if (asking || busy) return;
  const request = new AbortController();
  asking = request;
  const answer = $("answer");
  const question = $("question").value.trim();
  const history = $("history").checked;
  $("send").disabled = true;
  answer.replaceChildren(el("p", "正在查找依据…"));
  try {
    const result = await api(path("/ask"), "POST", { question, history }, request.signal);
    if (asking !== request) return;
    $("send").textContent = statusInfo.llm ? "提问" : "查资料";
    answer.replaceChildren(el("strong", history ? "含历史版本" : "助手可查 · 现行决策与笔记"));
    if (result.answer) answer.append(el("div", result.answer, "text"));
    answer.append(el("p", result.evidence.length ? `匹配 ${result.evidence.length} 条 · 点击查看来源` : "没有找到相关依据。"),
      ...result.evidence.map(entry => card(entry, true)));
  } catch (error) {
    if (asking !== request) return;
    answer.replaceChildren(el("p", error.message, "failure"));
    if (error.status === 409) $("send").textContent = "原题重查";
  } finally {
    if (asking === request) { asking = null; $("send").disabled = false; }
  }
};

$("mcp").onclick = action(() => show("MCP 接入", el("p", `项目 ID：${project.id}。在项目根目录使用与网页相同的数据库配置启动：`),
  el("code", `python -m mnema.mcp --project ${project.id}`)));

async function init() {
  statusInfo = await api("/status");
  const mode = statusInfo.dense ? "混合检索" : "BM25";
  $("mode").textContent = `${mode} · ${statusInfo.llm ? "AI 已启用" : "仅检索"}`;
  $("mode").onclick = action(() => show("运行模式",
    el("p", statusInfo.dense ? "混合检索：结合关键词和语义匹配。" : "BM25：按关键词相关性检索，未启用语义模型。"),
    el("p", statusInfo.llm ? `语言模型：${statusInfo.model}。提问会发送问题和相关内容，提取会发送原文。` : "未配置语言模型：提问只显示来源，不生成回答。决策可手动提交。")));
  if (statusInfo.llm) $("ask-title").textContent = "向项目提问";
  $("hint").textContent = statusInfo.llm ? "从现行决策和笔记中摘录原文，待审提议不参与回答。" : "默认查现行决策和笔记，不生成回答。待审提议不可见。";
  const saved = location.hash.match(/^#project-(\d+)$/);
  await refresh(saved ? Number(saved[1]) : undefined);
}
action(init)();

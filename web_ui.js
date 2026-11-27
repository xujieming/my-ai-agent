"use strict";

const $ = (id) => document.getElementById(id);
const list = $("workspaces");
const conversation = $("conversation");
const transcript = $("transcript");
const prompt = $("prompt");
const dialog = $("workspace-dialog");
const shellMode = $("shell-mode");
const shellApproval = $("shell-approval");
let token = location.hash.slice(1);
if (token) {
  sessionStorage.setItem("agentAccess", token);
  history.replaceState(null, "", location.pathname);
} else {
  token = sessionStorage.getItem("agentAccess") || "";
}

let state = { workspaces: [], sessions: [] };
let workspace, session, stream;
let opening = 0;
let refreshing = 0;
let titleRefresh;
let loading = false;
let submitting = false;
let connected = false;
let changingMode = false;

async function request(path, body, options = {}) {
  const headers = { "X-Local-Token": token };
  const method = options.method || (body === undefined ? "GET" : "POST");
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch("/api" + path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body), signal: options.signal,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.error || "请求失败，请重试。");
  }
  return options.raw ? response : response.json();
}

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function button(text, className, action) {
  const element = node("button", text, className);
  element.type = "button";
  element.addEventListener("click", () => action().catch(showError));
  return element;
}

function setNotice(message, error = false) {
  const notice = $("notice");
  notice.hidden = !message;
  notice.textContent = message || "";
  notice.classList.toggle("error", error);
}

function showError(error) {
  if (error.name !== "AbortError") setNotice(error.message, true);
}

function controls() {
  const running = Boolean(session?.run || stream);
  const busy = loading || submitting;
  const needsRestart = connected && !Object.hasOwn(state, "shellModes");
  $("new-session").disabled = !connected || !workspace || submitting;
  $("add-workspace").disabled = !connected;
  $("compact").disabled = running || busy || !session?.messages?.length;
  $("send").disabled = !connected || !workspace || running || busy || needsRestart;
  prompt.disabled = $("send").disabled;
  $("stop").hidden = !running;
  $("stop").disabled = !session?.run;
  $("shell-compatibility").hidden = !needsRestart;
  shellMode.value = state.shellModes?.[workspace] || "ask";
  shellMode.disabled = !connected || !workspace || loading || changingMode || needsRestart;
  shellMode.hidden = needsRestart;
  shellMode.classList.toggle("full-access", shellMode.value === "full");
}

function renderSidebar() {
  const fragment = document.createDocumentFragment();
  const nameCounts = new Map();
  for (const item of state.workspaces) {
    const key = item.name.toLowerCase();
    nameCounts.set(key, (nameCounts.get(key) || 0) + 1);
  }
  for (const item of state.workspaces) {
    const group = node("section", undefined, "workspace-group");
    const selected = item.path === workspace;
    const row = button(item.name, "workspace-row" + (selected ? " active" : ""),
      () => selectWorkspace(item.path));
    row.title = item.path;
    row.setAttribute("aria-expanded", String(selected));
    const rename = button("✎", "row-action", async () => editAlias(item));
    rename.title = "编辑工作区别名";
    rename.setAttribute("aria-label", rename.title + " · " + item.path);
    const heading = node("div", undefined, "sidebar-row");
    heading.append(row, rename);
    group.append(heading);
    if (nameCounts.get(item.name.toLowerCase()) > 1) {
      const path = node("div", item.path, "workspace-path-label");
      path.title = item.path;
      group.append(path);
    }
    if (selected) {
      const historyList = node("div", undefined, "session-list");
      for (const itemSession of state.sessions.filter((itemSession) => itemSession.workspace === item.path)) {
        const active = itemSession.id === session?.id;
        const historyRow = button(itemSession.title, "session-row" + (active ? " active" : ""),
          () => openSession(itemSession.id));
        historyRow.title = itemSession.title + " · " + new Date(itemSession.updated).toLocaleString();
        if (active) historyRow.setAttribute("aria-current", "true");
        const renameSession = button("✎", "row-action", async () => editSessionTitle(itemSession));
        renameSession.title = "重命名会话";
        renameSession.setAttribute("aria-label", renameSession.title + " · " + itemSession.title);
        const remove = button("×", "row-action remove-session", () => deleteSession(itemSession));
        remove.title = "删除会话";
        remove.setAttribute("aria-label", remove.title + " · " + itemSession.title);
        const entry = node("div", undefined, "sidebar-row session-entry");
        entry.append(historyRow, renameSession, remove);
        historyList.append(entry);
      }
      group.append(historyList);
    }
    fragment.append(group);
  }
  list.replaceChildren(fragment);
  const item = state.workspaces.find((item) => item.path === workspace);
  $("workspace-label").textContent = item?.name || "工作区";
  $("workspace-label").title = workspace || "";
  const activeSession = state.sessions.find((item) => item.id === session?.id);
  $("session-title").textContent = activeSession?.title || session?.title || "新会话";
  $("model").textContent = state.model || "";
  controls();
}

function inlineText(element, value) {
  for (const part of value.split(/(\x60[^\x60\n]+\x60|\*\*[^*\n]+\*\*)/g)) {
    if (part.startsWith("\x60") && part.endsWith("\x60") && part.length > 1) {
      element.append(node("code", part.slice(1, -1)));
    } else if (part.startsWith("**") && part.endsWith("**") && part.length > 3) {
      element.append(node("strong", part.slice(2, -2)));
    } else {
      element.append(document.createTextNode(part));
    }
  }
}

function markdown(container, value) {
  let code = null;
  let bullets = null;
  let paragraph = [];
  function flush() {
    if (!paragraph.length) return;
    const p = node("p");
    inlineText(p, paragraph.join("\n"));
    container.append(p);
    paragraph = [];
  }
  for (const line of value.split("\n")) {
    if (/^\s*\x60{3}/.test(line)) {
      flush();
      bullets = null;
      if (code) {
        code = null;
      } else {
        const pre = node("pre");
        code = node("code");
        pre.append(code);
        container.append(pre);
      }
    } else if (code) {
      code.append(document.createTextNode(line + "\n"));
    } else if (/^#{1,6} /.test(line)) {
      flush();
      bullets = null;
      const heading = node(line.startsWith("###") ? "h3" : "h2");
      inlineText(heading, line.replace(/^#{1,6} /, ""));
      container.append(heading);
    } else if (/^[-*] /.test(line)) {
      flush();
      if (!bullets) {
        bullets = node("ul");
        container.append(bullets);
      }
      const li = node("li");
      inlineText(li, line.slice(2));
      bullets.append(li);
    } else if (!line.trim()) {
      flush();
      bullets = null;
    } else {
      bullets = null;
      paragraph.push(line);
    }
  }
  flush();
}

function message(role, text, live = false) {
  const section = node("article", undefined, "message " + role + (live ? " streaming" : ""));
  if (role === "assistant") section.append(node("div", "Agent", "message-label"));
  const content = node("div", undefined, "content");
  if (role === "user" || live) content.textContent = text;
  else markdown(content, text);
  section.append(content);
  return section;
}

function toolResult(result, call, expanded) {
  const details = node("details", undefined, "tool-result");
  details.dataset.call = result.tool_use_id;
  details.open = expanded.has(result.tool_use_id);
  const title = node("summary");
  const hint = call?.input?.path ?? call?.input?.command ?? call?.input?.name ?? "";
  title.append(node("code", call?.name || "工具"), node("span", String(hint).slice(0, 160)));
  if (result.is_error) title.append(document.createTextNode(" · 未完成"));
  details.append(title);
  if (call?.name === "powershell" && typeof call.input?.command === "string") {
    details.append(node("pre", visibleCommand(call.input.command), "shell-command"));
  }
  details.append(node("pre", typeof result.content === "string" ? result.content : JSON.stringify(result.content, null, 2)));
  return details;
}

function emptyView() {
  const blank = node("section", undefined, "empty");
  const logo = node("span", undefined, "mark");
  logo.setAttribute("aria-hidden", "true");
  logo.append(node("i"), node("i"), node("i"), node("i"));
  blank.append(logo, node("h1", "今天想做什么？"));
  blank.append(node("p", workspace ? "提交任务后，文件操作和命令结果会出现在这里。" : "选择工作区后开始对话。"));
  const examples = node("div", undefined, "examples");
  for (const [title, text] of [
    ["概览项目", "概览当前工作区的结构，并告诉我项目的启动方式。"],
    ["查看 Git 状态", "查看当前 Git 分支和未提交的改动，给我一个摘要。"],
  ]) {
    examples.append(button(title, "", async () => {
      if (prompt.disabled) return;
      prompt.value = text;
      prompt.focus();
    }));
  }
  blank.append(examples);
  return blank;
}

function atBottom() {
  return transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight < 100;
}

function scrollToBottom() {
  transcript.scrollTop = transcript.scrollHeight;
}

function renderConversation(bottom = false) {
  const scroll = bottom || atBottom();
  const expanded = new Set(Array.from(conversation.querySelectorAll("details[open]"), (item) => item.dataset.call));
  const view = document.createDocumentFragment();
  const calls = new Map();
  for (const entry of session?.messages || []) {
    if (typeof entry.content === "string") {
      view.append(message(entry.role, entry.content));
      continue;
    }
    for (const block of entry.content) {
      if (block.type === "text" && block.text) view.append(message(entry.role, block.text));
      if (block.type === "tool_use") calls.set(block.id, block);
      if (block.type === "tool_result") view.append(toolResult(block, calls.get(block.tool_use_id), expanded));
    }
  }
  if (!view.childNodes.length) view.append(emptyView());
  conversation.replaceChildren(view);
  if (scroll) scrollToBottom();
}

function showSessionStatus() {
  if (session?.status === "cancelled") setNotice("任务已停止。");
  else if (session?.status === "interrupted") setNotice("上次任务中断。可以根据已保存的记录继续。");
  else if (session?.status === "error") setNotice(session.error || "任务执行失败。", true);
  else if (session?.cutoff) setNotice("已压缩较早的上下文。原始消息仍在上方。");
  else setNotice("");
}

async function refresh() {
  const version = ++refreshing;
  const next = await request("/state");
  if (version !== refreshing) return;
  state = next;
  renderSidebar();
  clearTimeout(titleRefresh);
  if (state.namingPending) scheduleTitleRefresh();
}

function scheduleTitleRefresh() {
  clearTimeout(titleRefresh);
  titleRefresh = setTimeout(() => refresh().catch(() => {}), 800);
}

function closeSidebar() {
  $("sidebar").classList.remove("open");
  $("toggle-sidebar").setAttribute("aria-expanded", "false");
}

async function openSession(id) {
  const version = ++opening;
  const sidebarSnapshot = state;
  loading = true;
  controls();
  try {
    const next = await request("/sessions/" + id);
    if (version !== opening) return;
    stream?.controller.abort();
    stream = null;
    hideShellApproval();
    session = next;
    workspace = next.workspace;
    if (state === sidebarSnapshot) {
      const history = state.sessions.find((entry) => entry.id === next.id);
      if (history) history.title = next.title;
    }
    prompt.value = "";
    sessionStorage.setItem("activeSession", next.id);
    sessionStorage.setItem("activeWorkspace", next.workspace);
    renderSidebar();
    renderConversation(true);
    showSessionStatus();
    closeSidebar();
    if (next.run) follow(id, next.run);
    if (next.namingPending) scheduleTitleRefresh();
  } finally {
    if (version === opening) {
      loading = false;
      controls();
    }
  }
}

async function selectWorkspace(path) {
  const latest = state.sessions.find((item) => item.workspace === path);
  if (latest) {
    await openSession(latest.id);
    return;
  }
  showDraft(path);
}

function showDraft(path) {
  ++opening;
  loading = false;
  stream?.controller.abort();
  stream = null;
  hideShellApproval();
  session = null;
  workspace = path;
  prompt.value = "";
  sessionStorage.removeItem("activeSession");
  sessionStorage.setItem("activeWorkspace", path);
  renderSidebar();
  renderConversation(true);
  setNotice("");
  closeSidebar();
}

function editAlias(item) {
  const aliasDialog = $("alias-dialog");
  aliasDialog.dataset.workspace = item.path;
  $("alias-workspace-path").textContent = item.path;
  $("workspace-alias").value = item.name;
  $("alias-error").hidden = true;
  aliasDialog.showModal();
  $("workspace-alias").select();
}

function editSessionTitle(item) {
  const titleDialog = $("title-dialog");
  titleDialog.dataset.sessionId = item.id;
  $("title-input").value = item.title;
  $("title-error").hidden = true;
  titleDialog.showModal();
  $("title-input").select();
}

async function deleteSession(item) {
  const id = item.id;
  const current = session?.id === id ? session : await request("/sessions/" + id);
  if (current.run || (session?.id === id && submitting)) {
    throw new Error("请先停止或等待此会话中的任务，再删除会话。");
  }
  const hasMessages = Boolean(current.messages.length);
  if (hasMessages && !window.confirm(`确定删除「${item.title}」的全部对话记录？此操作无法撤销。`)) return;
  const emptyCheck = hasMessages ? "" : "?empty=1";
  await request("/sessions/" + id + emptyCheck, undefined, { method: "DELETE" });
  if (session?.id === id) showDraft(item.workspace);
  await refresh();
}

function follow(id, run) {
  stream?.controller.abort();
  hideShellApproval();
  const watch = { id, run, controller: new AbortController(), offset: 0, live: null, pending: null };
  stream = watch;
  session.run = run;
  controls();
  setNotice("任务进行中…");
  consume(watch).catch((error) => {
    if (stream !== watch) return;
    setNotice(error.message, true);
    controls();
  });
}

function clearLive(watch) {
  watch.live?.remove();
  watch.pending?.remove();
  watch.live = null;
  watch.pending = null;
  hideShellApproval();
}

function hideShellApproval() {
  shellApproval.hidden = true;
  shellApproval.replaceChildren();
  delete shellApproval.dataset.approval;
}

function visibleCommand(command) {
  return command.replace(/[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/gu,
    (char) => "\\u" + char.charCodeAt(0).toString(16).padStart(4, "0"));
}

function showShellCommand(watch, event) {
  watch.pending?.remove();
  watch.pending = null;
  const command = node("pre", visibleCommand(event.command), "shell-command");
  const context = node("div", event.workspace + " · 超时 " + event.timeout + " 秒", "shell-context");
  if (!event.approval) {
    const bottom = atBottom();
    const label = event.mode === "assist" ? "PowerShell · 已自动批准" : "PowerShell · 完全访问权限";
    watch.pending = node("div", undefined, "pending-tool");
    watch.pending.append(node("div", label), context, command);
    conversation.append(watch.pending);
    setNotice("正在执行 PowerShell…");
    if (bottom) scrollToBottom();
    return;
  }
  const actions = node("div", undefined, "shell-approval-actions");
  async function decide(allowed) {
    for (const action of actions.children) action.disabled = true;
    try {
      await request("/sessions/" + watch.id + "/shell-approval",
        { run: watch.run, approval: event.approval, allowed });
    } catch (error) {
      for (const action of actions.children) action.disabled = false;
      if (stream === watch) showError(error);
    }
  }
  actions.append(button("拒绝", "quiet-button", () => decide(false)),
    button("批准本次", "send-button", () => decide(true)));
  shellApproval.dataset.approval = event.approval;
  shellApproval.replaceChildren(node("h2", "批准这条 PowerShell 命令？"), context, command, actions);
  shellApproval.hidden = false;
  setNotice("等待 PowerShell 审批…");
}

async function handleEvent(watch, event) {
  if (event.type === "text") {
    const bottom = atBottom();
    if (!watch.live) {
      watch.live = message("assistant", "", true);
      conversation.append(watch.live);
    }
    watch.live.lastElementChild.append(document.createTextNode(event.value));
    if (bottom) scrollToBottom();
  } else if (event.type === "tool") {
    const bottom = atBottom();
    watch.pending?.remove();
    const label = event.name === "powershell" ? "准备 PowerShell 命令" : "正在执行 " + event.name;
    watch.pending = node("div", label, "pending-tool");
    conversation.append(watch.pending);
    setNotice(label + "…");
    if (bottom) scrollToBottom();
  } else if (event.type === "shell") {
    showShellCommand(watch, event);
  } else if (event.type === "shell_decision") {
    if (shellApproval.dataset.approval === event.approval) hideShellApproval();
    setNotice(event.allowed ? "已批准，正在执行 PowerShell…" : "已拒绝这条 PowerShell 命令。");
  } else if (event.type === "reset") {
    clearLive(watch);
    setNotice(event.detail);
  } else if (event.type === "notice") {
    setNotice(event.detail);
  } else if (event.type === "checkpoint" || event.type === "done") {
    const next = await request("/sessions/" + watch.id, undefined, { signal: watch.controller.signal });
    if (stream !== watch) return;
    session = next;
    clearLive(watch);
    renderConversation();
    if (event.type === "done") {
      session.run = null;
      stream = null;
      showSessionStatus();
      if (event.detail) setNotice(event.detail, true);
      await refresh();
      prompt.focus();
    }
  }
}

async function consume(watch) {
  for (let attempt = 0; attempt < 3 && stream === watch; attempt += 1) {
    try {
      const url = "/sessions/" + watch.id + "/events?run=" + watch.run + "&after=" + watch.offset;
      const response = await request(url, undefined, { raw: true, signal: watch.controller.signal });
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      try {
        while (stream === watch) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += value;
          const lines = buffer.split("\n");
          buffer = lines.pop();
          for (const line of lines) {
            if (!line.trim() || stream !== watch) continue;
            const event = JSON.parse(line);
            await handleEvent(watch, event);
            watch.offset = event.seq;
          }
        }
      } finally {
        await reader.cancel().catch(() => {});
        reader.releaseLock();
      }
    } catch (error) {
      if (error.name === "AbortError" || stream !== watch) return;
      if (attempt === 2) throw error;
    }
    if (stream === watch) await new Promise((resolve) => setTimeout(resolve, 250));
  }
  if (stream === watch) throw new Error("实时连接中断，刷新页面可重新接入任务。");
}

async function submit(event) {
  event.preventDefault();
  const text = prompt.value.trim();
  if (!text || $("send").disabled) return;
  submitting = true;
  const version = opening;
  controls();
  try {
    const id = session?.id;
    const result = id
      ? await request("/sessions/" + id + "/send", { text })
      : await request("/sessions", { workspace, text });
    if (opening === version) {
      sessionStorage.setItem("activeSession", result.id);
      await openSession(result.id);
    }
    await refresh();
  } finally {
    submitting = false;
    controls();
  }
}

$("composer").addEventListener("submit", (event) => submit(event).catch(showError));
prompt.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    $("composer").requestSubmit();
  }
});
$("new-session").addEventListener("click", () => {
  showDraft(workspace);
  prompt.focus();
});
$("compact").addEventListener("click", async () => {
  const id = session.id;
  try {
    const { run } = await request("/sessions/" + id + "/compact", {});
    if (session?.id === id) follow(id, run);
  } catch (error) {
    showError(error);
  }
});
$("stop").addEventListener("click", async () => {
  $("stop").disabled = true;
  setNotice("正在停止…");
  try {
    await request("/sessions/" + session.id + "/cancel", { run: session.run });
  } catch (error) {
    controls();
    showError(error);
  }
});
shellMode.addEventListener("change", async () => {
  const mode = shellMode.value;
  const path = workspace;
  const confirmed = mode === "full" && window.confirm(
    "启用后，当前工作区的 PowerShell 命令会以你的账户权限直接运行，包括访问工作区外文件和联网。确定启用？");
  if (mode === "full" && !confirmed) {
    controls();
    return;
  }
  changingMode = true;
  controls();
  try {
    await request("/workspaces/shell-mode", { workspace: path, mode, confirmed });
    await refresh();
  } catch (error) {
    showError(error);
  } finally {
    changingMode = false;
    controls();
  }
});
$("add-workspace").addEventListener("click", () => {
  $("workspace-path").value = "";
  $("workspace-error").hidden = true;
  dialog.showModal();
});
$("close-workspace").addEventListener("click", () => dialog.close());
$("workspace-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const add = event.currentTarget.querySelector("[type=submit]");
  add.disabled = true;
  try {
    const { path } = await request("/workspaces", { path: $("workspace-path").value });
    await refresh();
    await selectWorkspace(path);
    dialog.close();
  } catch (error) {
    $("workspace-error").textContent = error.message;
    $("workspace-error").hidden = false;
  } finally {
    add.disabled = false;
  }
});
$("close-alias").addEventListener("click", () => $("alias-dialog").close());
$("alias-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const save = event.currentTarget.querySelector("[type=submit]");
  const aliasDialog = $("alias-dialog");
  save.disabled = true;
  try {
    await request("/workspaces/alias", { workspace: aliasDialog.dataset.workspace, alias: $("workspace-alias").value });
    await refresh();
    aliasDialog.close();
  } catch (error) {
    $("alias-error").textContent = error.message;
    $("alias-error").hidden = false;
  } finally {
    save.disabled = false;
  }
});
$("close-title").addEventListener("click", () => $("title-dialog").close());
$("title-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const save = event.currentTarget.querySelector("[type=submit]");
  const titleDialog = $("title-dialog");
  const id = titleDialog.dataset.sessionId;
  if (save.disabled) return;
  save.disabled = true;
  try {
    await request("/sessions/" + id + "/title", { title: $("title-input").value });
    await refresh();
    if (titleDialog.dataset.sessionId === id) titleDialog.close();
  } catch (error) {
    if (titleDialog.dataset.sessionId !== id || !titleDialog.open) return;
    $("title-error").textContent = error.message;
    $("title-error").hidden = false;
  } finally {
    save.disabled = false;
  }
});
$("toggle-sidebar").addEventListener("click", () => {
  const expanded = $("sidebar").classList.toggle("open");
  $("toggle-sidebar").setAttribute("aria-expanded", String(expanded));
});

async function start() {
  controls();
  await refresh();
  connected = true;
  const savedSession = sessionStorage.getItem("activeSession");
  if (state.sessions.some((item) => item.id === savedSession)) {
    await openSession(savedSession);
    return;
  }
  const savedWorkspace = sessionStorage.getItem("activeWorkspace");
  if (state.workspaces.some((item) => item.path === savedWorkspace)) {
    showDraft(savedWorkspace);
    return;
  }
  await selectWorkspace(state.defaultWorkspace);
}
start().catch(showError);

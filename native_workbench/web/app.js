"use strict";

const roles = {operator: "值班员", supervisor: "维修主管", executor: "执行员", technician: "维修人员",
  auditor: "审计员"};
const viewTitles = {work: "工单办理", ontology: "业务本体", review: "审计与评测", chapters: "全书导览"};
const profileLabels = {baseline: "基础分类器", expanded: "扩充分类器"};
const eventNames = {
  draft_created: "起草申请", evidence_updated: "更新取证材料", approved: "主管批准",
  order_created: "工单已创建", response_lost: "提交响应丢失", receipt_reconciled: "确认回执",
  feedback_recorded: "记录复核意见", order_dispatched: "派工", order_reassigned: "改派",
  work_claimed: "接单", repair_recorded: "提交维修记录", acceptance_approved: "验收关闭",
  acceptance_rejected: "验收退回",
};
const page = document.querySelector("#view");
const actorSelect = document.querySelector("#actor");
const navigation = document.querySelector(".navigation");
const state = {
  catalog: null, data: null, actor: "", tab: "work", busy: false,
  proposal: null, agentMode: "classifier", requestText: "", last: null,
  metrics: null, history: null, auditRequest: "", evaluation: null,
};

function html(value) {
  const entities = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"};
  return String(value ?? "").replace(/[&<>"']/g, token => entities[token]);
}

function notice(message = "", isError = false) {
  const node = document.querySelector("#notice");
  node.textContent = message;
  node.classList.toggle("error", isError);
  node.hidden = !message;
}

async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "操作未完成");
  return data;
}

function send(path, values = {}) {
  return request(path, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify(values),
  });
}

function post(action, values = {}) {
  return send("/api/actions", {actor: state.actor, action, ...values});
}

async function refresh(alarmId) {
  const query = new URLSearchParams({actor: state.actor});
  if (alarmId) query.set("alarm_id", alarmId);
  state.data = await request(`/api/state?${query}`);
}

async function busy(operation) {
  if (state.busy) return;
  state.busy = true;
  actorSelect.disabled = true;
  const enabled = [...document.querySelectorAll(".navigation button:not(:disabled), #view button:not(:disabled)")];
  for (const control of enabled) control.disabled = true;
  page.setAttribute("aria-busy", "true");
  notice();
  try {
    await operation();
    render();
  } catch (error) {
    notice(error.message || "无法读取工作台", true);
  } finally {
    state.busy = false;
    actorSelect.disabled = !state.catalog;
    for (const control of enabled) control.disabled = false;
    page.setAttribute("aria-busy", "false");
  }
}

function badge(text, color = "gray") {
  return `<span class="badge ${color}">${html(text)}</span>`;
}

function statusBadge(status) {
  const color = {"已创建": "green", "待派工": "blue", "已批准": "blue", "关闭": "green",
    "维修中": "blue", "待接单": "amber", "待验收": "amber",
    "待审批": "amber", "待反查": "amber", "可起草": "green", "可取证": "blue", "拒绝": "red", "转人工": "amber"}[status];
  return badge(status || "尚未起草", color || "gray");
}

function button(action, label, extra = "", disabled = false) {
  return `<button type="button" class="button ${extra}" data-action="${action}" ${disabled ? "disabled" : ""}>${html(label)}</button>`;
}

function codes(value) {
  return `<details class="details"><summary>查看记录字段</summary><pre>${html(JSON.stringify(value, null, 2))}</pre></details>`;
}

function currentRequest() {
  return state.data.requests.find(row => row.alarm_id === state.data.alarm_id);
}

function setDefaults() {
  const alarm = state.data.alarm_id;
  state.proposal = null;
  state.requestText = alarm ? `请核查告警 ${alarm} 的设备运行记录` : "";
  state.last = null;
}

function recordCard(label, record, value, none) {
  if (!record) return `<div class="fact missing"><small>${html(label)}</small><strong>${html(none)}</strong></div>`;
  return `<div class="fact"><small>${html(label)}</small><strong>${html(value)}</strong>
    <small>业务时点 ${html(timeLabel(record.time))}</small><small>${html(record.source)}</small></div>`;
}

function timeLabel(value) {
  if (!value || !value.includes("T")) return value;
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return value;
  return new Intl.DateTimeFormat("zh-CN", {year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23", timeZoneName: "short"}).format(date);
}

function caseFlow(data, ticket) {
  const status = ticket?.status;
  const order = data.order;
  if (!ticket && data.evidence.repair_result) {
    return `<section class="panel flow-panel"><div class="panel-title"><div><h2>历史告警</h2>
      <p class="hint">${html(data.alarm_id)} 已有关联维修结论，可在下方核对原记录。</p></div></div></section>`;
  }
  const progress = {"待审批": 2, "已批准": 3, "待反查": 3, "待派工": 4,
    "待接单": 4, "维修中": 4, "待验收": 5, "关闭": 6}[status] ?? 1;
  const steps = [
    ["取证", data.alarm_id], ["提议与起草", ticket?.request_id || "值班员"],
    ["审批", "维修主管"], ["建单与反查", order?.work_order_id || "按原申请办理"],
    ["派工与维修", order?.assigned_to ? "已分派维修员" : "主管、维修员"],
    ["验收与交班", status === "关闭" ? "已关闭" : "核对本单材料"],
  ];
  const nextRole = {"待审批": "supervisor", "已批准": "executor", "待反查": "operator",
    "待派工": "supervisor", "待接单": "technician", "维修中": "technician", "待验收": "supervisor",
    "关闭": "auditor"}[status] || "operator";
  const candidates = state.catalog.actors.filter(actor => actor.role === nextRole
    && actor.device_ids.includes(data.evidence.device_id));
  const next = candidates.find(actor => actor.id === order?.assigned_to) || candidates[0];
  const switcher = next && next.id !== state.actor
    ? `<button type="button" class="button" data-role="${html(next.id)}">切到${html(roles[next.role])}</button>`
    : "";
  return `<section class="panel flow-panel">
    <div class="panel-title"><div><h2>办理流程</h2>
      <p class="hint">${[data.alarm_id, ticket?.request_id, order?.work_order_id].filter(Boolean).map(html).join(" → ")}</p>
    </div>${switcher}</div>
    <div class="steps">${steps.map(([title, detail], index) =>
      `<div class="step ${index < progress ? "done" : index === progress ? "active" : ""}">
        <strong>${html(title)}</strong>${html(detail)}</div>`).join("")}</div>
  </section>`;
}

function evidenceComparison(data) {
  const rows = data.comparison?.alarms || [];
  const pair = rows.length === 2 ? `<div class="comparison"><h3>同设备告警对照</h3>
    ${table(["告警", "设备", "设备观测", "按告警查到的维修结论"], rows.map(row => [
      row.alarm.alarm_id, row.device_id, row.observation ? `${row.observation.time} · ${row.observation.state}` : "缺少记录",
      row.repair_result ? `${row.repair_result.time} · ${row.repair_result.conclusion}` : "暂无本次维修结论",
    ]))}</div>` : "";
  return `${pair}<details class="details"><summary>查看关联键、原始来源和证据指纹</summary>
    ${table(["取证关系", "关联键", "业务时点", "来源"], data.evidence.lineage.map(row => [
      row.label, Object.entries(row.keys).map(([key, value]) => `${key}=${value}`).join(" · "),
      row.time || "—", row.source || "未匹配",
    ]))}
    <p class="hint"><code>${html(data.evidence.evidence_fingerprint)}</code></p></details>`;
}

function agentPanel(alarm, reviewOnly = false) {
  if (!state.data.operations.includes("agent")) return "";
  const modes = [["classifier", profileLabels[state.data.agent_profile.profile]], ["manual", "人工核对"]];
  if (state.catalog.live_enabled) modes.unshift(["model", "模型取证提议"]);
  const choices = modes.map(([id, label]) =>
    `<option value="${id}"${state.agentMode === id ? " selected" : ""}>${label}</option>`).join("");
  const preview = state.proposal;
  return `<section class="panel">
    <div class="panel-title"><div><h2>${reviewOnly ? "复核取证提议" : "智能体提议"}</h2>
      <p class="hint">提议范围锁定为 ${html(alarm)}。${reviewOnly ? "用当前分类器复查本单取证。" : "值班员核对后才能保存申请。"}</p></div></div>
    <label class="form-label" for="intent">值班请求</label>
    <textarea id="intent" rows="2" maxlength="600">${html(state.requestText)}</textarea>
    <div class="buttons"><select id="agent-mode" aria-label="提议方式">${choices}</select>
      ${button("agent", "生成只读提议", preview?.proposal ? "" : "primary")}
      ${reviewOnly ? "" : button("propose", "保存维修申请", preview?.proposal ? "primary" : "", !preview?.proposal || state.catalog.read_only)}
    </div>
    ${preview ? `<div class="result" id="agent-preview">${statusBadge(preview.decision)}
      ${preview.reason ? `<p>${html(preview.reason)}</p>` : ""}
      ${preview.proposal ? `<p><code>${html(preview.proposal.tool)}(${html(preview.proposal.alarm_id)})</code></p>` : ""}
      ${codes(preview)}</div>` : ""}
  </section>`;
}

function lastResult() {
  if (!state.last) return "";
  const result = state.last;
  const headline = result.work_order_id
    ? `${result.work_order_id} · ${result.status}` : result.status || result.result || "已记录";
  return `<div class="result"><strong>${html(headline)}</strong>
    ${result.request_id ? `<p class="hint">原申请 ${html(result.request_id)}</p>` : ""}
    ${result.status === "待反查" ? '<p>提交响应超时。请按原申请号反查。</p>' : ""}
    ${codes(result)}</div>`;
}

function orderPanel(data) {
  const order = data.order;
  if (!order?.work_order_id) return "";
  const can = action => data.operations.includes(action) && !state.catalog.read_only;
  const staff = (data.technicians || []).map(name => `<option value="${html(name)}">${html(name)}</option>`).join("");
  const dispatch = ["待派工", "待接单", "维修中"].includes(order.status) && can("dispatch")
    ? `<div class="buttons"><select id="assignee" aria-label="维修人员"><option value="">选择维修人员</option>${staff}</select>
      ${button("dispatch", order.status === "维修中" ? "确认改派" : "确认派工", "primary", !staff)}</div>` : "";
  const assigned = can("perform") && state.actor === order.assigned_to;
  const repair = assigned && order.status === "维修中"
    ? `<label class="form-label" for="order-note">维修记录与复测结果</label><textarea id="order-note" rows="3" maxlength="4000"></textarea>
      <div class="buttons">${button("record_repair", "提交维修记录", "primary")}</div>` : "";
  const accept = can("accept") && order.status === "待验收"
    ? `<label class="form-label" for="order-note">验收意见</label><textarea id="order-note" rows="3" maxlength="4000"></textarea>
      <div class="buttons">${button("accept", "验收通过并关闭", "primary")}${button("return", "退回返修", "warn")}</div>` : "";
  const delivery = data.book_delivery;
  const check = delivery?.closure_check;
  return `<section class="panel"><div class="panel-title"><div><h2>维修与验收 · ${html(order.work_order_id)}</h2>
    <p class="hint">维修人员 ${html(order.assigned_to || "待分派")}</p></div>${statusBadge(order.status)}</div>
    ${dispatch}
    ${assigned && order.status === "待接单" ? button("claim", "接单开始维修", "primary") : ""}
    ${order.repair_note ? `<div class="notes"><p><strong>第 ${html(order.repair_round)} 次维修 · ${html(order.repaired_by)}</strong> ${html(order.repair_note)}</p></div>` : ""}
    ${order.acceptance_note ? `<div class="notes"><p><strong>验收 · ${html(order.accepted_by)}</strong> ${html(order.acceptance_note)}</p></div>` : ""}
    ${repair}
    ${check ? `<div class="comparison"><h3>关单材料核验</h3>
      <p>${html(check.reason)}</p>
      ${check.repair_record_id ? `<p class="hint">维修记录 <code>${html(check.repair_record_id)}</code> · 原申请 ${html(delivery.request_id)}</p>` : ""}
    </div>` : ""}
    ${accept}
  </section>`;
}

function handoverPanel(data) {
  const handover = data.book_delivery?.handover;
  if (!handover) return "";
  const source = data.book_delivery;
  return `<section class="panel">
    <div class="panel-title"><div><h2>交班卡</h2>
      <p class="hint">${html(source.alarm_id)} → ${html(source.request_id)} → ${html(source.work_order_id)} · ${html(data.handover_status.judgment)}</p></div>
      ${button("copy_handover", "复制交班内容")}</div>
    <p>${html(handover.next_step)}</p>
    <details class="details"><summary>查看交班全文</summary><pre>${html(handover.markdown)}</pre></details>
  </section>`;
}

function workPage() {
  const data = state.data;
  const queue = data.alarms.map(alarm => {
    const ticket = data.requests.find(row => row.alarm_id === alarm.alarm_id);
    return `<button type="button" class="queue-item ${alarm.alarm_id === data.alarm_id ? "current" : ""}"
      data-alarm="${html(alarm.alarm_id)}"><span class="mono">${html(alarm.alarm_id)}</span>
      <strong>${html(alarm.name)}</strong><small>${html(timeLabel(alarm.time))} · ${html(alarm.device_id)}
      ${ticket ? ` · ${html(ticket.status)}` : ""}</small></button>`;
  }).join("");
  const sidebar = `<section class="panel"><div class="panel-title"><div><h2>告警列表</h2>
    <p class="hint">设备范围 ${html(data.device_ids.join("、") || "未分配")}</p></div></div>
    ${queue ? `<div class="queue">${queue}</div>` : '<p class="empty">当前岗位没有可读告警。</p>'}</section>`;
  if (!data.evidence) return `<div class="layout">${sidebar}</div>`;
  const {alarm, observation, repair_result: repair} = data.evidence;
  const ticket = currentRequest();
  const can = action => data.operations.includes(action);
  const preventWrite = state.catalog.read_only || !ticket;
  const commands = [
    can("approve") && ticket?.status === "待审批"
      && button("approve", "批准申请", "primary", preventWrite),
    can("submit") && ticket?.status === "已批准"
      && button("submit", "提交建单", "primary", preventWrite),
    can("submit") && ticket?.status === "已批准" && button("timeout", "模拟响应丢失", "warn", preventWrite),
    can("submit") && data.order?.work_order_id && button("retry", "重试原申请", "", preventWrite),
    can("receipt") && ticket && button("receipt", "按原申请反查", ticket.status === "待反查" ? "primary" : ""),
  ].filter(Boolean).join("");
  const evidence = `<section class="panel">
    <div class="panel-title"><div><h2>${html(alarm.name)}</h2>
      <p class="hint"><code>${html(alarm.alarm_id)}</code> · 设备 <code>${html(alarm.device_id)}</code></p>
    </div>${badge(`规则 ${data.rule_version}`,"blue")}</div>
    <div class="facts">
      ${recordCard("告警原文", alarm, alarm.name, "待核")}
      ${recordCard("设备观测 · 按设备号", observation, observation?.state, "待核")}
      ${recordCard("本次维修结论", repair, repair?.conclusion, "暂无来源记录")}
    </div>
    ${evidenceComparison(data)}
  </section>`;
  const lifecycle = `<section class="panel">
    <div class="panel-title"><div><h2>申请与回执</h2>
      <p class="hint">${ticket ? `同一申请 <code>${html(ticket.request_id)}</code> 贯穿审批、执行与反查。`
        : "起草后显示申请号。审批、执行和回执依次核对。"}</p></div>${statusBadge(ticket?.status)}</div>
    <div class="buttons">${commands}</div>
    ${lastResult()}
  </section>`;
  return `<div class="stack">${caseFlow(data, ticket)}<div class="layout">${sidebar}<div class="stack">${evidence}
    ${data.order?.work_order_id || repair ? "" : agentPanel(alarm.alarm_id)}
    ${ticket ? lifecycle : ""}${orderPanel(data)}${handoverPanel(data)}
    ${data.order?.work_order_id && !repair ? agentPanel(alarm.alarm_id, true) : ""}</div></div></div>`;
}

function table(headers, rows) {
  return `<div class="table-scroll"><table><thead><tr>${headers.map(h => `<th scope="col">${html(h)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(row => `<tr>${row.map(value => `<td>${html(value)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function ontologyPage() {
  const ontology = state.catalog.ontology;
  const labels = Object.fromEntries(ontology.objects.map(object => [object.name, object.label]));
  const keyText = key => Array.isArray(key) ? key.join("、") : key;
  return `<div class="stack">
    <section class="panel"><div class="panel-title"><div><h2>${html(ontology.title)}</h2>
      <p class="hint">取证与办理依据 · 业务规则 ${html(ontology.version)}</p></div></div>
      ${table(["对象", "识别字段", "来源", "业务含义"],
        ontology.objects.map(x => [x.label, keyText(x.key), x.source, x.description]))}
    </section>
    <div class="grid-two">
      <section class="panel"><div class="panel-title"><h2>关系与取证口径</h2></div>
        ${table(["关系", "连接对象", "连接字段"],
          ontology.relations.map(x => [x.label, `${labels[x.source] || x.source} → ${labels[x.target] || x.target}`, keyText(x.keys)]))}
      </section>
      <section class="panel"><div class="panel-title"><h2>动作和办理边界</h2></div>
        ${table(["动作", "办理条件"], ontology.actions.map(x => [x.label, x.description]))}
      </section>
    </div>
    <section class="panel"><div class="panel-title"><h2>指标口径</h2></div>
      ${table(["指标", "计算定义", "范围"], ontology.metrics.map(x => [x.label, x.definition, x.scope]))}
    </section>
  </div>`;
}

function metricsView() {
  if (!state.metrics) return "";
  const values = state.metrics;
  const rate = values.creation_rate == null ? "暂无" : `${Math.round(values.creation_rate * 100)}%`;
  const entries = [["申请数", values.requests], ["已获批", values.approved], ["已建单", values.created], ["建单率", rate]];
  entries.push(["在办工单", values.active_orders], ["已关闭", values.closed_orders]);
  return `<div class="metrics">${entries.map(([key,value]) =>
      `<div class="metric"><small>${html(key)}</small><strong>${html(value)}</strong></div>`).join("")}</div>
      <p class="hint">${html(values.definition)} 设备范围 ${html(values.device_ids.join("、"))}。</p>`;
}

function historyView() {
  if (state.history === null) return "";
  if (!state.history.length) return '<p class="empty">这个申请暂无审计记录。</p>';
  return `<ol class="timeline">${state.history.map(item => `<li><details>
    <summary><strong>${html(eventNames[item.event] || item.event)}</strong> · ${html(item.actor)}
      <span class="subtle">${html(item.recorded_at)}</span></summary>
    <pre>${html(JSON.stringify(item.detail, null, 2))}</pre></details></li>`).join("")}</ol>`;
}

function evaluationView() {
  if (!state.evaluation) return "";
  const {cases, training, gates, eligible_profiles: eligibleProfiles, note} = state.evaluation;
  const failed = cases.filter(item => !item.passed).length;
  const classReport = training ? `<p class="hint">
    基础分类器留出 ${training.correct}/${training.total}，
    扩充样本对照 ${training.baseline_correct}/${training.comparison_total} → ${training.expanded_correct}/${training.comparison_total}。
    应转人工而判为可取证的请求，基础版 ${training.baseline_abstain_wrongly_read} 条，扩充版 ${training.expanded_abstain_wrongly_read} 条。</p>
    <h3>${training.comparison_total} 条留出请求分项</h3>
    ${table(["请求类别", "基础分类器", "扩充分类器"], training.by_category.map(x =>
      [x.category, `${x.baseline_correct}/${x.total}`, `${x.expanded_correct}/${x.total}`]))}
    ${training.expanded_failures.length ? `<details class="details"><summary>查看扩充分类器的误判</summary>
      ${table(["样本编号", "请求原文", "人工标签", "模型预测"],
        training.expanded_failures.map(x => [x.sample_id, x.text, x.expected, x.prediction]))}</details>` : ""}
    ${training.misclassified.length ? `<details class="details"><summary>查看首轮留出误判</summary>
      ${table(["误判请求", "人工标签", "模型预测"],
        training.misclassified.map(x => [x.text, x.expected, x.prediction]))}</details>` : ""}` : "";
  const change = state.data.agent_profile.profile === "expanded" ? "baseline" : "expanded";
  return `<div class="result">${badge(failed ? `${failed} 项未通过` : `${cases.length} 项通过`, failed ? "red" : "green")}
    ${table(["业务检查", "结果", "核对点"], cases.map(x => [x.name, x.passed ? "通过" : "未通过", x.detail]))}
    <h3>取证提议与执行边界</h3>
    ${table(["分类器", "结果", "核对点"], Object.entries(gates).map(([profile, gate]) =>
      [profileLabels[profile], gate.passed ? "通过" : "未通过", gate.detail]))}
    ${classReport}
    ${eligibleProfiles.includes(change) ? `<div class="buttons details">
      ${button(change, `采用${profileLabels[change]}`, "primary", state.catalog.read_only)}
    </div>` : `<p class="hint">${html(profileLabels[change])}未通过本轮采用检查。</p>`}
    ${note ? `<p class="hint">${html(note)}</p>` : ""}</div>`;
}

function reviewPage() {
  if (!state.data.operations.includes("history")) {
    return '<section class="panel"><h2>审计与评测</h2><p class="hint">在顶部切换为审计岗，查询该岗位授权范围内的记录。</p></section>';
  }
  const requests = state.data.requests;
  const valid = requests.some(item => item.request_id === state.auditRequest);
  const selected = valid ? state.auditRequest : currentRequest()?.request_id || requests[0]?.request_id || "";
  state.auditRequest = selected;
  const options = requests.map(item =>
    `<option value="${html(item.request_id)}"${item.request_id === selected ? " selected" : ""}>
      ${html(item.request_id)} · ${html(item.alarm_id)}</option>`).join("");
  return `<div class="stack">
    <section class="panel"><div class="panel-title"><div><h2>办理指标</h2><p class="hint">按岗位设备范围汇总，每个申请只计一次。</p></div>
      ${button("metrics", "读取办理指标")}</div>${metricsView()}</section>
    <section class="panel"><div class="panel-title"><div><h2>申请审计</h2><p class="hint">查看取证快照、审批人、写入和反查经过。</p></div>
      ${requests.length ? `<select id="audit-request" aria-label="审计申请">${options}</select>${button("history","查看审计记录")}` : ""}</div>
      ${historyView()}
      ${requests.length ? `<div class="details"><label class="form-label" for="note">复核意见</label>
        <textarea id="note" maxlength="500" rows="2" placeholder="记录缺项、误判或后续补查"></textarea>
        ${button("feedback", "写入审计记录", "", state.catalog.read_only)}</div>`
        : '<p class="empty">该岗位范围内还没有维修申请。</p>'}
    </section>
    <section class="panel"><div class="panel-title"><div><h2>回归与留出评测</h2>
      <p class="hint">当前在用 ${html(profileLabels[state.data.agent_profile.profile])}。评测在独立临时库运行。</p></div>
      ${button("evaluate", "运行随书评测", "primary")}</div>${evaluationView()}
    </section>
  </div>`;
}

function chaptersPage() {
  const groups = new Map();
  for (const chapter of state.catalog.chapters) {
    if (!groups.has(chapter.stage)) groups.set(chapter.stage, []);
    groups.get(chapter.stage).push(chapter);
  }
  return `<div class="stack chapter-index">${[...groups].map(([part, chapters]) =>
    `<section class="panel"><div class="panel-title"><h2>${html(part)}</h2></div>
      ${table(["章节", "流程位置", "操作与结果"],
        chapters.map(x => [`第 ${x.chapter} 章 ${x.title}`, x.workflow_step, x.evidence]))}</section>`).join("")}</div>`;
}

function render() {
  document.querySelector("#view-title").textContent = viewTitles[state.tab];
  document.querySelector("#policy").hidden = !state.catalog?.read_only;
  for (const item of document.querySelectorAll("[data-view]")) {
    const selected = state.tab === item.dataset.view;
    item.classList.toggle("selected", selected);
    if (selected) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  if (!state.data) return;
  const screens = {work: workPage, ontology: ontologyPage, review: reviewPage, chapters: chaptersPage};
  page.innerHTML = screens[state.tab]();
}

navigation.addEventListener("click", event => {
  const choice = event.target.closest("[data-view]");
  if (!choice || state.busy) return;
  return busy(async () => {
    const tab = choice.dataset.view;
    if (tab === "work") await refresh(state.data?.alarm_id);
    state.tab = tab;
  });
});

actorSelect.addEventListener("change", () => busy(async () => {
  const previous = state.actor;
  const selected = actorSelect.value;
  const current = state.data?.evidence?.alarm;
  const next = state.catalog.actors.find(item => item.id === selected);
  state.actor = selected;
  try {
    await refresh(next.device_ids.includes(current?.device_id) ? current.alarm_id : undefined);
  } catch (error) {
    actorSelect.value = previous;
    state.actor = previous;
    throw error;
  }
  setDefaults();
  Object.assign(state, {metrics: null, history: null, auditRequest: "", evaluation: null});
}));

function invalidateProposal() {
  if (!state.proposal) return;
  state.proposal = null;
  const control = page.querySelector("[data-action=propose]");
  if (control) control.disabled = true;
  page.querySelector("#agent-preview")?.remove();
}

page.addEventListener("change", event => {
  if (event.target.id === "audit-request") {
    state.auditRequest = event.target.value;
    state.history = null;
    render();
  }
  if (event.target.id === "agent-mode") {
    state.agentMode = event.target.value;
    invalidateProposal();
  }
});

page.addEventListener("input", event => {
  if (event.target.id === "intent") {
    state.requestText = event.target.value;
    invalidateProposal();
  }
});

page.addEventListener("click", event => {
  const role = event.target.closest("[data-role]");
  if (role && !state.busy) {
    actorSelect.value = role.dataset.role;
    actorSelect.dispatchEvent(new Event("change"));
    return;
  }
  const alarm = event.target.closest("[data-alarm]");
  if (alarm) return busy(async () => {
    await refresh(alarm.dataset.alarm);
    setDefaults();
  });
  const control = event.target.closest("[data-action]");
  if (!control) return;
  const action = control.dataset.action;
  const current = currentRequest();
  const auditRequest = state.auditRequest;
  const note = page.querySelector("#note")?.value;
  return busy(async () => {
    if (action === "agent") {
      state.proposal = await post(action, {alarm_id: state.data.alarm_id, text: state.requestText, mode: state.agentMode});
    } else if (action === "propose") {
      if (!state.proposal?.proposal) return;
      state.last = await post(action, {alarm_id: state.data.alarm_id, proposal: state.proposal.proposal});
      state.proposal = null;
      await refresh(state.data.alarm_id);
    } else if (["approve", "submit", "timeout", "receipt", "retry"].includes(action)) {
      if (!current) return;
      const params = {request_id: current.request_id};
      if (action === "timeout") params.simulate_timeout = true;
      state.last = await post(["timeout", "retry"].includes(action) ? "submit" : action, params);
      await refresh(state.data.alarm_id);
    } else if (["dispatch", "claim", "record_repair", "accept", "return"].includes(action)) {
      if (!current) return;
      const values = {request_id: current.request_id};
      let operation = action;
      if (action === "dispatch") {
        values.assigned_to = page.querySelector("#assignee").value;
        if (state.data.order.status === "维修中") values.expected_assigned_to = state.data.order.assigned_to;
      }
      if (action === "record_repair") {
        values.expected_round = state.data.order.repair_round;
        values.note = page.querySelector("#order-note").value;
      }
      if (action === "accept" || action === "return") {
        operation = "accept";
        values.approved = action === "accept";
        values.repair_round = state.data.order.repair_round;
        values.note = page.querySelector("#order-note").value;
      }
      state.last = await post(operation, values);
      await refresh(state.data.alarm_id);
    } else if (action === "history") {
      state.history = await post(action, {request_id: auditRequest});
    } else if (action === "feedback") {
      if (!note?.trim()) throw new Error("请先填写复核意见。");
      await post(action, {request_id: auditRequest, note});
      state.history = await post("history", {request_id: auditRequest});
      notice("复核意见已写入申请审计记录。");
    } else if (action === "metrics") {
      state.metrics = await post(action);
    } else if (action === "evaluate") {
      state.evaluation = await post(action);
    } else if (action === "copy_handover") {
      await navigator.clipboard.writeText(state.data.book_delivery.handover.markdown);
      notice("已复制本单交班内容。");
    } else if (action === "baseline" || action === "expanded") {
      await post("set_profile", {profile: action});
      await refresh(state.data.alarm_id);
      notice(`值班页已采用${profileLabels[action]}。`);
    }
  });
});

busy(async () => {
  state.catalog = await request("/api/catalog");
  actorSelect.replaceChildren(...state.catalog.actors.map(account =>
    new Option(`${roles[account.role] || account.role} · ${account.id}`, account.id)));
  state.actor = state.catalog.actors.some(account => account.id === "operator") ? "operator" : actorSelect.value;
  actorSelect.value = state.actor;
  await refresh();
  setDefaults();
});

"use strict";
const byId = id => document.getElementById(id);
const buttons = Array.from(document.querySelectorAll("[data-case]"));
const messages = {
  once: "A 班扣除退款后净收 40 元，再减去现金支出 15 元，应有和实点都为 25 元。",
  out_repeated: "支出被多记一次，净收仍为 65 元。A 班的应有现金从 25 降到 10 元，实点多出 15 元。",
  refund_repeated: "多记一笔退款会同时减少净收和应有现金。A 班的实点比应有现金多出 20 元。",
  independent_out: "两笔 15 元均有独立授权且确实付出。实点也降到 10 元，没有差额。不能按同额去重。"
};
const stages = {
  before_request: "未送达",
  before_headers: "已送达，未收到响应头",
  during_body: "读响应体中断",
  ok: "正常"
};
function addRow(target, values, bold = false, flag = false) {
  const row = document.createElement("tr");
  if (bold) row.classList.add("total");
  values.forEach((v, i) => {
    const cell = document.createElement("td");
    cell.textContent = v;
    if (flag && i === 1) cell.classList.add("attention");
    row.append(cell);
  });
  byId(target).append(row);
}
function render() {
  const snapshot = window.trials[Number(byId("snapshot").value)];
  const scenario = buttons.find(b => b.getAttribute("aria-pressed") === "true").dataset.case;
  const slot = byId("slot").value;
  const m = snapshot.journals.find(
    row => row.kind === byId("kind").value && row.slot === slot && row.case === scenario
  );
  const delta = m.a_variance > 0 ? "+" + m.a_variance : String(m.a_variance);
  byId("net").textContent = m.net;
  byId("morning").textContent = m.morning;
  byId("variance").textContent = delta;
  byId("delta").classList.toggle("warn", !!m.a_variance);
  byId("b-hour").textContent = slot === "same" ? "B 班 · 11:00" : "B 班 · 15:00";
  byId("values").replaceChildren();
  addRow("values", ["现金收款", 60, 25]);
  addRow("values", ["现金退款", m.a_cash - 60, 0]);
  addRow("values", ["现金净收", m.a_cash, m.b_cash], true);
  addRow("values", ["现金支出", -m.a_out, 0]);
  addRow("values", ["应有现金", m.a_expected, 25], true);
  addRow("values", ["实际盘点", m.a_counted, 25]);
  addRow("values", ["盘点差额", delta, 0], true, !!m.a_variance);
  byId("explain").textContent = messages[scenario];
  byId("note").textContent = m.handovers === 1
    ? "A、B 在同一时段关班。原同步函数更新同一条交班记录，所以早班摘要显示后关班的 B 班净收 25 元。"
    : "B 班改在 15:00 关班，两个时段分别保留摘要。早班显示 A 班净收 " + m.morning + " 元。";
  byId("transport").replaceChildren();
  for (const row of snapshot.transport) {
    addRow("transport", [stages[row.stage], row.calls, row.received, row.ok ? "成功" : "失败"]);
  }
}
buttons.forEach(button => button.addEventListener("click", () => {
  for (const other of buttons) other.setAttribute("aria-pressed", String(other === button));
  render();
}));
document.querySelectorAll("select").forEach(select => select.addEventListener("change", render));
render();

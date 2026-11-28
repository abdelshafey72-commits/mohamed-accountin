// حساب - واجهة المستخدم
const $ = (s, r = document) => r.querySelector(s);
const app = $("#app");
let META = null;
let ME = null;
const can = (p) => ME?.permissions.includes(p);

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (v) => Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const today = () => new Date().toISOString().slice(0, 10);

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  const data = res.headers.get("content-type")?.includes("json") ? await res.json() : await res.text();
  if (res.status === 401 && !path.startsWith("/api/auth/")) { showLogin(); }
  if (!res.ok) {
    const err = new Error("request failed");
    err.errors = data?.errors || (data?.detail ? [typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)] : ["حدث خطأ غير متوقع"]);
    throw err;
  }
  return data;
}

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.add("hidden"), 3500);
}
const errBox = (errs, title = "تعذر الحفظ:") => `<div class="alert bad"><strong>${title}</strong><ul>${errs.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></div>`;

function modal(html) { $("#modalBox").innerHTML = html; $("#modal").classList.remove("hidden"); }
function closeModal() { $("#modal").classList.add("hidden"); }
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });

const STATUS = {
  signed: ["موقعة - بانتظار الإرسال", "b-info"], local: ["موقعة محليًا (غير مرسلة)", "b-muted"],
  reported: ["تم الإبلاغ", "b-ok"], cleared: ["معتمدة", "b-ok"], warning: ["مقبولة مع تحذيرات", "b-warn"],
  rejected: ["مرفوضة", "b-bad"], error: ["فشل الإرسال", "b-bad"],
};
const badge = (s) => { const [t, c] = STATUS[s] || [s, "b-muted"]; return `<span class="badge ${c}">${t}</span>`; };
const DOC = { invoice: "فاتورة", credit: "إشعار دائن", debit: "إشعار مدين" };
const PSTATE = { paid: ["مدفوعة", "b-ok"], partial: ["مدفوعة جزئيًا", "b-warn"], unpaid: ["غير مدفوعة", "b-bad"] };
const pbadge = (s) => { const [t, c] = PSTATE[s] || [s, "b-muted"]; return `<span class="badge ${c}">${t}</span>`; };
const SUB = { standard: "ضريبية", simplified: "مبسطة" };
const ACC_TYPES = { asset: "أصول", liability: "خصوم", equity: "حقوق ملكية", revenue: "إيرادات", expense: "مصروفات" };

function formData(form) {
  const d = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    d[el.name] = el.type === "checkbox" ? el.checked : el.value;
  }
  return d;
}
const field = (name, label, value = "", attrs = "") =>
  `<div><label>${label}</label><input name="${name}" value="${esc(value)}" ${attrs}></div>`;

// ------------------------------------------------------------ لوحة التحكم
async function pageDashboard() {
  const [d, alerts] = await Promise.all([api("/api/dashboard"), api("/api/alerts")]);
  const sc = d.invoice_status_counts;
  app.innerHTML = `
    <h1>لوحة التحكم</h1>
    ${can("settings") && !d.company_ready ? `<div class="alert warn">أكمل بيانات المنشأة أولًا من صفحة <a href="#/zatca">الإعدادات</a>.</div>` : ""}
    ${can("settings") && d.units_active < d.units_total ? `<div class="alert info">${d.units_total - d.units_active} من وحدات الفوترة غير مربوطة بالهيئة. فواتيرها تُوقَّع محليًا ولا تُرسل. <a href="#/zatca">أكمل الربط</a></div>` : ""}
    <div class="grid g4">
      <div class="card stat"><div class="label">مبيعات اليوم</div><div class="value">${money(d.today_sales)}</div><div class="muted">${d.today_count} فاتورة</div></div>
      ${d.month_revenue !== undefined ? `
      <div class="card stat"><div class="label">إيرادات الشهر</div><div class="value">${money(d.month_revenue)}</div></div>
      <div class="card stat"><div class="label">مصروفات الشهر</div><div class="value">${money(d.month_expenses)}</div></div>
      <div class="card stat"><div class="label">صافي ربح الشهر</div><div class="value">${money(d.month_net)}</div></div>` : ""}
    </div>
    <div class="card alerts">
      <div class="toolbar"><h2>تنبيهات الفوترة الإلكترونية</h2>
        ${alerts.length && can("sales") ? `<button class="btn sm" id="retryAll">إعادة إرسال المعلّق الآن</button>` : ""}</div>
      ${alerts.length ? alerts.map((a) => `<div class="alert ${a.level === "info" ? "info" : a.level}"><span>${esc(a.message)}</span>
        <a class="btn sm" href="#/invoice/${a.invoice_id}">عرض</a></div>`).join("")
        : `<p class="muted">لا توجد تنبيهات. جميع الفواتير أُرسلت بنجاح.</p>`}
      <p class="muted" style="margin:8px 0 0">يعيد النظام تلقائيًا إرسال الفواتير التي فشل إرسالها، على فترات تتباعد تدريجيًا.</p>
    </div>
    <div class="card"><h2>حالة الفواتير لدى الهيئة</h2>
      <div class="row-actions">${Object.keys(sc).length ? Object.entries(sc).map(([s, n]) => `${badge(s)} <strong>${n}</strong>`).join(" &nbsp; ") : `<span class="muted">لا توجد فواتير بعد</span>`}</div>
    </div>
    <div class="row-actions">${can("pos") ? `<a class="btn primary" href="#/pos">نقطة البيع</a>` : ""}${can("sales") ? `<a class="btn" href="#/new-invoice">+ فاتورة جديدة</a>` : ""}</div>`;
  const rb = $("#retryAll");
  if (rb) rb.onclick = async () => {
    rb.disabled = true;
    const r = await api("/api/invoices/retry", { method: "POST" });
    toast(`تمت محاولة ${r.attempted} فاتورة، نجح منها ${r.succeeded}`);
    pageDashboard();
  };
}

// ------------------------------------------------------------ الفواتير
let INV_FILTERS = {};
async function pageInvoices() {
  const F = INV_FILTERS;
  const qs = new URLSearchParams(Object.entries(F).filter(([, v]) => v)).toString();
  const [list, customers] = await Promise.all([api(`/api/invoices?${qs}`), can("sales") ? api("/api/customers") : []]);
  const sgn = (i) => i.doc_type === "credit" ? -1 : 1;
  const tot = list.reduce((t, i) => ({ net: t.net + sgn(i) * i.subtotal, vat: t.vat + sgn(i) * i.vat_total, total: t.total + sgn(i) * i.total,
    out: t.out + i.outstanding }), { net: 0, vat: 0, total: 0, out: 0 });
  const sel = (name, label, opts) => `<div><label>${label}</label><select name="${name}"><option value="">الكل</option>${opts.map(([k, v]) => `<option value="${k}" ${String(F[name] || "") === String(k) ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></div>`;
  app.innerHTML = `
    <div class="toolbar"><h1>الفواتير</h1>
      <div class="row-actions"><a class="btn" href="/api/invoices/export?${qs}">تصدير Excel</a>
        ${can("sales") ? `<a class="btn primary" href="#/new-invoice">+ فاتورة جديدة</a>` : ""}</div></div>
    <form id="fForm" class="card grid g4 no-print">
      ${field("q", "رقم الفاتورة", F.q || "", 'placeholder="بحث…"')}
      ${field("date_from", "من تاريخ", F.date_from || "", 'type="date"')}${field("date_to", "إلى تاريخ", F.date_to || "", 'type="date"')}
      ${can("sales") ? sel("customer_id", "العميل", customers.map((c) => [c.id, c.name])) : ""}
      ${sel("doc_type", "نوع المستند", Object.entries(DOC))}${sel("subtype", "نوع الفاتورة", Object.entries(SUB))}
      ${sel("payment_state", "حالة السداد", Object.entries(PSTATE).map(([k, [t]]) => [k, t]))}
      ${sel("status", "حالة الهيئة", Object.entries(STATUS).map(([k, [t]]) => [k, t]))}
      <div class="row-actions" style="align-self:end"><button class="btn primary">بحث</button><button type="button" class="btn" id="fClear">مسح الفلاتر</button></div>
    </form>
    <div class="card table-wrap"><table>
      <thead><tr><th>الرقم</th><th>النوع</th><th>العميل</th><th>الوحدة</th><th>التاريخ</th><th class="num">الإجمالي</th><th>الهيئة</th><th>السداد</th><th></th></tr></thead>
      <tbody>${list.map((i) => `<tr>
        <td><a href="#/invoice/${i.id}">${esc(i.number)}</a></td>
        <td>${DOC[i.doc_type]} ${SUB[i.subtype]}</td><td>${esc(i.customer_name)}</td><td>${esc(i.unit_name)}</td><td>${i.issue_date}</td>
        <td class="num">${i.doc_type === "credit" ? "-" : ""}${money(i.total)}</td><td>${badge(i.status)}</td>
        <td>${i.doc_type === "credit" ? "—" : pbadge(i.payment_state)}${i.payment_state === "partial" ? `<div class="muted" style="font-size:12px">المتبقي ${money(i.outstanding)}</div>` : ""}</td>
        <td class="row-actions">
          <a class="btn sm" href="#/invoice/${i.id}">عرض</a><a class="btn sm" href="/api/invoices/${i.id}/pdf">PDF</a>
          ${["signed", "error"].includes(i.status) ? `<button class="btn sm" data-submit="${i.id}">إرسال للهيئة</button>` : ""}
        </td></tr>`).join("") || `<tr><td colspan="9" class="muted">لا توجد فواتير مطابقة</td></tr>`}</tbody>
      ${list.length ? `<tfoot><tr><td colspan="5">الإجمالي (${list.length} مستند) — قبل الضريبة ${money(tot.net)} — الضريبة ${money(tot.vat)}</td>
        <td class="num">${money(tot.total)}</td><td></td><td colspan="2">المتبقي: ${money(tot.out)}</td></tr></tfoot>` : ""}
    </table></div>`;
  $("#fForm").onsubmit = (e) => { e.preventDefault(); INV_FILTERS = formData(e.target); pageInvoices(); };
  $("#fClear").onclick = () => { INV_FILTERS = {}; pageInvoices(); };
  app.querySelectorAll("[data-submit]").forEach((b) => b.onclick = async () => {
    b.disabled = true;
    try { const r = await api(`/api/invoices/${b.dataset.submit}/submit`, { method: "POST" }); toast(STATUS[r.status]?.[0] || r.status); }
    catch (e) { toast(e.errors.join("، ")); }
    pageInvoices();
  });
}

async function pageNewInvoice() {
  const [customers, products, units] = await Promise.all([api("/api/customers"), api("/api/products"), api("/api/units")]);
  const reasons = Object.entries(META.exemption_reasons).map(([k, v]) => `<option value="${k}">${k} - ${esc(v)}</option>`).join("");
  app.innerHTML = `
    <h1>فاتورة جديدة</h1>
    <div id="errs"></div>
    <form id="invForm">
      <div class="card grid g4">
        <div><label>نوع الفاتورة</label><select name="subtype">
          <option value="simplified">مبسطة (للأفراد B2C)</option><option value="standard">ضريبية (للمنشآت B2B)</option></select></div>
        <div><label>نوع المستند</label><select name="doc_type">
          <option value="invoice">فاتورة</option><option value="credit">إشعار دائن (مرتجع/خصم)</option><option value="debit">إشعار مدين</option></select></div>
        <div><label>العميل</label><select name="customer_id"><option value="">عميل نقدي</option>
          ${customers.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select></div>
        <div><label>طريقة الدفع</label><select name="payment_means">
          ${Object.entries(META.payment_means).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></div>
        <div><label>وحدة الفوترة (الفرع/الجهاز)</label><select name="egs_unit_id">
          ${units.filter((u) => u.active).map((u) => `<option value="${u.id}" ${ME.egs_unit_id === u.id ? "selected" : ""}>${esc(u.name)} — ${esc(u.branch_name)}</option>`).join("")}</select></div>
        <div><label><input type="checkbox" name="paid" checked style="width:auto"> مدفوعة (غير آجلة)</label></div>
        <div class="credit-only hidden">${field("due_date", "تاريخ الاستحقاق", "", 'type="date"')}</div>
        <div class="note-only hidden">${field("billing_reference", "رقم الفاتورة الأصلية")}</div>
        <div class="note-only hidden" style="grid-column: span 2">${field("reason", "سبب الإشعار")}</div>
        <div style="grid-column: 1 / -1">${field("note", "ملاحظات (اختياري)")}</div>
      </div>
      <div class="card">
        <div class="toolbar"><h2>البنود</h2><button type="button" class="btn sm" id="addLine">+ إضافة بند</button></div>
        <div class="table-wrap"><table class="lines-table">
          <thead><tr><th style="width:24%">الصنف</th><th>الوصف</th><th style="width:90px">الكمية</th><th style="width:110px">السعر</th><th style="width:90px">خصم</th><th style="width:150px">الضريبة</th><th class="num">الإجمالي</th><th></th></tr></thead>
          <tbody id="lines"></tbody>
        </table></div>
        <div class="totals" id="totals"></div>
      </div>
      <div class="row-actions">
        <button class="btn primary" type="submit" id="saveBtn">إصدار الفاتورة وإرسالها للهيئة</button>
        <a class="btn" href="#/invoices">إلغاء</a>
      </div>
    </form>`;
  const form = $("#invForm");
  const readLines = mountLines("#lines", "#totals", products);
  $("#addLine").onclick = () => readLines.add();
  form.paid.onchange = () => $(".credit-only").classList.toggle("hidden", form.paid.checked);
  form.doc_type.onchange = () => document.querySelectorAll(".note-only").forEach((e) => e.classList.toggle("hidden", form.doc_type.value === "invoice"));
  form.onsubmit = async (e) => {
    e.preventDefault();
    const d = formData(form);
    const body = { ...d, customer_id: d.customer_id ? Number(d.customer_id) : null, egs_unit_id: Number(d.egs_unit_id),
      due_date: d.paid ? null : (d.due_date || null), lines: readLines() };
    $("#saveBtn").disabled = true;
    try {
      const inv = await api("/api/invoices", { method: "POST", body });
      toast(`تم إصدار ${inv.number}: ${STATUS[inv.status]?.[0]}`);
      location.hash = `#/invoice/${inv.id}`;
    } catch (err) { $("#errs").innerHTML = errBox(err.errors); window.scrollTo(0, 0); $("#saveBtn").disabled = false; }
  };
}

// محرر بنود مشترك (الفواتير وعروض الأسعار)
function mountLines(tbodySel, totalsSel, products, initial = []) {
  const reasons = Object.entries(META.exemption_reasons).map(([k, v]) => `<option value="${k}">${k} - ${esc(v)}</option>`).join("");
  const prodOpts = `<option value="">— بند يدوي —</option>` + products.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("");
  const r2 = (n) => Math.round((n + Number.EPSILON) * 100) / 100;
  const rows = () => [...$(tbodySel).children].map((tr) => ({
    product_id: $(".l-prod", tr).value ? Number($(".l-prod", tr).value) : null,
    name: $(".l-name", tr).value, quantity: Number($(".l-qty", tr).value), unit_price: Number($(".l-price", tr).value),
    discount: Number($(".l-disc", tr).value || 0), tax_category: $(".l-cat", tr).value,
    tax_percent: $(".l-cat", tr).value === "S" ? 15 : 0, exemption_code: $(".l-ex", tr).value, _tr: tr,
  }));
  function recalc() {
    let sub = 0, vat = 0;
    for (const l of rows()) {
      $(".l-ex", l._tr).classList.toggle("hidden", l.tax_category === "S");
      const net = r2(l.quantity * l.unit_price - l.discount), v = r2(net * l.tax_percent / 100);
      $(".l-total", l._tr).textContent = money(net + v);
      sub += net; vat += v;
    }
    $(totalsSel).innerHTML = `<div><span>الإجمالي قبل الضريبة</span><span>${money(sub)}</span></div>
      <div><span>ضريبة القيمة المضافة</span><span>${money(vat)}</span></div>
      <div class="grand"><span>الإجمالي</span><span>${money(sub + vat)} ر.س</span></div>`;
  }
  function add(l = {}) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><select class="l-prod">${prodOpts}</select></td>
      <td><input class="l-name" placeholder="اسم البند"></td>
      <td><input class="l-qty" type="number" step="0.001" min="0.001" value="1"></td>
      <td><input class="l-price" type="number" step="0.01" min="0" value="0"></td>
      <td><input class="l-disc" type="number" step="0.01" min="0" value="0"></td>
      <td><select class="l-cat"><option value="S">15%</option><option value="Z">صفر %</option><option value="E">معفى</option><option value="O">خارج النطاق</option></select>
          <select class="l-ex hidden" style="margin-top:4px"><option value="">سبب الإعفاء…</option>${reasons}</select></td>
      <td class="num l-total">0.00</td>
      <td><button type="button" class="btn sm danger l-del">×</button></td>`;
    $(tbodySel).appendChild(tr);
    if (l.name !== undefined) {
      $(".l-prod", tr).value = l.product_id || ""; $(".l-name", tr).value = l.name; $(".l-qty", tr).value = l.quantity;
      $(".l-price", tr).value = l.unit_price; $(".l-disc", tr).value = l.discount || 0; $(".l-cat", tr).value = l.tax_category || "S";
      $(".l-ex", tr).value = l.exemption_code || "";
    }
    $(".l-prod", tr).onchange = (e) => {
      const p = products.find((x) => x.id == e.target.value);
      if (p) { $(".l-name", tr).value = p.name; $(".l-price", tr).value = p.unit_price; $(".l-cat", tr).value = p.tax_category; $(".l-ex", tr).value = p.exemption_code || ""; }
      recalc();
    };
    $(".l-del", tr).onclick = () => { tr.remove(); recalc(); };
    tr.querySelectorAll("input,select").forEach((el) => el.addEventListener("input", recalc));
    recalc();
  }
  (initial.length ? initial : [{}]).forEach(add);
  const read = () => rows().map(({ _tr, ...l }) => l);
  read.add = () => add();
  return read;
}

async function pageInvoice(id) {
  const inv = await api(`/api/invoices/${id}`);
  const c = inv.company, cu = inv.customer;
  const title = inv.doc_type === "invoice" ? (inv.subtype === "standard" ? "فاتورة ضريبية" : "فاتورة ضريبية مبسطة") : DOC[inv.doc_type];
  const resp = inv.zatca_response;
  const vr = resp?.validationResults;
  const msgs = vr ? [...(vr.errorMessages || []), ...(vr.warningMessages || [])] : [];
  app.innerHTML = `
    <div class="toolbar no-print">
      <h1>${esc(inv.number)} ${badge(inv.status)}</h1>
      <div class="row-actions">
        ${["signed", "error"].includes(inv.status) ? `<button class="btn primary" id="sendBtn">إرسال للهيئة</button>` : ""}
        ${can("sales") && inv.outstanding > 0 && inv.customer_id ? `<button class="btn primary" id="payBtn">تسجيل تحصيل</button>` : ""}
        <button class="btn" onclick="print()">طباعة A4</button>
        ${inv.subtype === "simplified" ? `<a class="btn" href="#/receipt/${inv.id}">إيصال حراري</a>` : ""}
        <a class="btn" href="/api/invoices/${inv.id}/pdf">PDF/A-3</a>
        <a class="btn" href="/api/invoices/${inv.id}/xml">تنزيل XML</a>
        <a class="btn" href="#/invoices">رجوع</a>
      </div>
    </div>
    ${!inv.paid && inv.doc_type !== "credit" ? `<div class="alert ${inv.outstanding > 0 ? "warn" : "ok"} no-print">فاتورة آجلة ${pbadge(inv.payment_state)} —
      المتبقي: <strong>${money(inv.outstanding)} ر.س</strong>${inv.due_date ? ` — تاريخ الاستحقاق: ${inv.due_date}` : ""}</div>` : ""}
    ${msgs.length ? `<div class="alert ${inv.status === "rejected" ? "bad" : "warn"} no-print"><strong>رسائل الهيئة:</strong><ul>${msgs.map((m) => `<li>${esc(m.code)}: ${esc(m.message)}</li>`).join("")}</ul></div>` : ""}
    ${inv.status === "error" ? `<div class="alert bad no-print">فشل الاتصال بالهيئة: <pre class="json">${esc(JSON.stringify(resp, null, 2))}</pre></div>` : ""}
    <div class="inv-paper">
      <div class="inv-head">
        <div>
          <h2>${title}</h2>
          <div class="kv">
            <span>رقم الفاتورة</span><span>${esc(inv.number)}</span>
            <span>تاريخ الإصدار</span><span>${inv.issue_date} ${inv.issue_time}</span>
            ${inv.billing_reference ? `<span>الفاتورة الأصلية</span><span>${esc(inv.billing_reference)}</span><span>السبب</span><span>${esc(inv.reason)}</span>` : ""}
            <span>المعرف (UUID)</span><span style="font-size:12px">${inv.uuid}</span>
            <span class="no-print">الوحدة / المستخدم</span><span class="no-print">${esc(inv.unit_name)} / ${esc(inv.created_by)}</span>
          </div>
        </div>
        <img src="/api/invoices/${inv.id}/qr.png" alt="رمز QR">
      </div>
      <div class="grid g2" style="margin-bottom:16px">
        <div><strong>البائع</strong><div class="kv" style="margin-top:6px">
          <span>الاسم</span><span>${esc(c.name)}</span><span>الرقم الضريبي</span><span>${esc(c.vat_number)}</span>
          <span>السجل التجاري</span><span>${esc(c.crn)}</span>
          <span>العنوان</span><span>${esc([c.building_number, c.street, c.district, c.city, c.postal_code].filter(Boolean).join("، "))}</span></div></div>
        <div><strong>المشتري</strong><div class="kv" style="margin-top:6px">
          ${cu ? `<span>الاسم</span><span>${esc(cu.name)}</span>${cu.vat_number ? `<span>الرقم الضريبي</span><span>${esc(cu.vat_number)}</span>` : ""}
          <span>العنوان</span><span>${esc([cu.building_number, cu.street, cu.district, cu.city, cu.postal_code].filter(Boolean).join("، "))}</span>`
          : `<span>الاسم</span><span>عميل نقدي</span>`}</div></div>
      </div>
      <div class="table-wrap"><table>
        <thead><tr><th>#</th><th>البند</th><th class="num">الكمية</th><th class="num">السعر</th><th class="num">الخصم</th><th class="num">الصافي</th><th class="num">الضريبة</th><th class="num">الإجمالي</th></tr></thead>
        <tbody>${inv.lines.map((l, i) => `<tr><td>${i + 1}</td><td>${esc(l.name)}${l.tax_category !== "S" ? ` <small class="muted">(${esc(META.tax_categories[l.tax_category])})</small>` : ""}</td>
          <td class="num">${l.quantity}</td><td class="num">${money(l.unit_price)}</td><td class="num">${money(l.discount)}</td><td class="num">${money(l.net)}</td><td class="num">${money(l.vat)} <small>(${l.tax_percent}%)</small></td><td class="num">${money(l.net + l.vat)}</td></tr>`).join("")}</tbody>
      </table></div>
      <div class="totals" style="margin-top:14px">
        <div><span>الإجمالي غير شامل الضريبة</span><span>${money(inv.subtotal)}</span></div>
        <div><span>مجموع ضريبة القيمة المضافة</span><span>${money(inv.vat_total)}</span></div>
        <div class="grand"><span>الإجمالي شامل الضريبة</span><span>${money(inv.total)} ر.س</span></div>
      </div>
      ${inv.note ? `<p class="muted">${esc(inv.note)}</p>` : ""}
    </div>
    <details class="card no-print" style="margin-top:18px"><summary>بيانات تقنية (التجزئة والسلسلة)</summary>
      <div class="kv" style="margin-top:10px; direction:ltr; text-align:left; grid-template-columns: 140px 1fr; word-break: break-all;">
        <span>ICV</span><span>${inv.icv}</span><span>Invoice Hash</span><span>${esc(inv.invoice_hash)}</span><span>PIH</span><span>${esc(inv.pih)}</span>
      </div>
      ${resp ? `<pre class="json">${esc(JSON.stringify({ ...resp, clearedInvoice: resp.clearedInvoice ? "(…)" : undefined }, null, 2))}</pre>` : ""}
    </details>`;
  const pb = $("#payBtn");
  if (pb) pb.onclick = () => voucherModal("receipt", { partyId: inv.customer_id, onDone: () => pageInvoice(id) });
  const sb = $("#sendBtn");
  if (sb) sb.onclick = async () => {
    sb.disabled = true;
    try { await api(`/api/invoices/${id}/submit`, { method: "POST" }); } catch (e) { toast(e.errors.join("، ")); }
    pageInvoice(id);
  };
}

// ------------------------------------------------------------ العملاء والمنتجات
function crudPage({ title, path, columns, formHtml, toBody, rowActions, excel }) {
  return async function render() {
    const list = await api(`/api/${path}`);
    app.innerHTML = `
      <div class="toolbar"><h1>${title}</h1><div class="row-actions">
        ${excel && can("masters") ? `<button class="btn" id="impBtn">استيراد من Excel</button><a class="btn" href="/api/excel/${excel}/export">تصدير Excel</a>` : ""}
        ${can("masters") ? `<button class="btn primary" id="addBtn">+ إضافة</button>` : ""}</div></div>
      <div class="card table-wrap"><table>
        <thead><tr>${columns.map((c) => `<th class="${c.num ? "num" : ""}">${c.label}</th>`).join("")}<th></th></tr></thead>
        <tbody>${list.map((o) => `<tr>${columns.map((c) => `<td class="${c.num ? "num" : ""}">${c.render ? c.render(o) : esc(o[c.key])}</td>`).join("")}
          <td class="row-actions">${rowActions ? rowActions(o) : ""}${can("masters") ? `<button class="btn sm" data-edit="${o.id}">تعديل</button><button class="btn sm danger" data-del="${o.id}">حذف</button>` : ""}</td></tr>`).join("")
          || `<tr><td colspan="${columns.length + 1}" class="muted">لا توجد بيانات</td></tr>`}</tbody>
      </table></div>`;
    const open = (o = {}) => {
      modal(`<h2>${o.id ? "تعديل" : "إضافة"}</h2><div id="mErr"></div><form id="mForm">${formHtml(o)}
        <div class="row-actions" style="margin-top:16px"><button class="btn primary">حفظ</button><button type="button" class="btn" onclick="closeModal()">إلغاء</button></div></form>`);
      $("#mForm").onsubmit = async (e) => {
        e.preventDefault();
        try {
          await api(`/api/${path}${o.id ? "/" + o.id : ""}`, { method: o.id ? "PUT" : "POST", body: toBody(formData(e.target)) });
          closeModal(); toast("تم الحفظ"); render();
        } catch (err) { $("#mErr").innerHTML = errBox(err.errors); }
      };
    };
    if ($("#addBtn")) $("#addBtn").onclick = () => open();
    if ($("#impBtn")) $("#impBtn").onclick = () => importModal(excel, title, render);
    app.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => open(list.find((o) => o.id == b.dataset.edit)));
    app.querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => {
      if (!confirm("تأكيد الحذف؟")) return;
      try { await api(`/api/${path}/${b.dataset.del}`, { method: "DELETE" }); render(); } catch (e) { toast(e.errors.join("، ")); }
    });
  };
}

const pageCustomers = crudPage({
  title: "العملاء", path: "customers",
  excel: "customers",
  columns: [{ key: "name", label: "الاسم" }, { key: "vat_number", label: "الرقم الضريبي" }, { key: "city", label: "المدينة" }, { key: "phone", label: "الجوال" },
    { label: "الرصيد", num: true, render: (o) => `<strong>${money(o.balance)}</strong>` }],
  rowActions: (o) => can("sales") ? `<a class="btn sm" href="#/statement/customer/${o.id}">كشف حساب</a>` : "",
  formHtml: (o) => `<div class="grid g2">
    ${field("name", "الاسم *", o.name, "required")}
    <div><label>النوع</label><select name="kind"><option value="business">منشأة</option><option value="individual" ${o.kind === "individual" ? "selected" : ""}>فرد</option></select></div>
    ${field("vat_number", "الرقم الضريبي (15 رقمًا)", o.vat_number, 'maxlength="15"')}
    <div><label>نوع الهوية (إن لم يوجد رقم ضريبي)</label><select name="id_scheme">
      ${[["", "—"], ["CRN", "سجل تجاري"], ["NAT", "هوية وطنية"], ["IQA", "إقامة"], ["PAS", "جواز سفر"], ["700", "الرقم الموحد 700"], ["MOM", "ترخيص وزارة الموارد"], ["MLS", "ترخيص بلدي"], ["SAG", "ترخيص منشآت"], ["GCC", "هوية خليجية"], ["TIN", "رقم ضريبي أجنبي"], ["OTH", "أخرى"]]
        .map(([k, v]) => `<option value="${k}" ${o.id_scheme === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
    ${field("id_value", "رقم الهوية/السجل", o.id_value)}
    ${field("street", "الشارع", o.street)}${field("building_number", "رقم المبنى (4 أرقام)", o.building_number, 'maxlength="4"')}
    ${field("additional_number", "الرقم الإضافي", o.additional_number, 'maxlength="4"')}${field("district", "الحي", o.district)}
    ${field("city", "المدينة", o.city)}${field("postal_code", "الرمز البريدي", o.postal_code)}
    ${field("country", "الدولة (رمز من حرفين)", o.country || "SA", 'maxlength="2"')}
    ${field("phone", "الجوال", o.phone)}${field("email", "البريد الإلكتروني", o.email, 'type="email"')}</div>`,
  toBody: (d) => d,
});

const pageProducts = crudPage({
  title: "المنتجات والخدمات", path: "products", excel: "products",
  columns: [{ key: "name", label: "الاسم" }, { key: "sku", label: "الرمز" }, { label: "السعر", num: true, render: (o) => money(o.unit_price) },
    { label: "الضريبة", render: (o) => o.tax_category === "S" ? `${o.tax_percent}%` : esc(META.tax_categories[o.tax_category]) },
    { label: "المخزون", num: true, render: (o) => o.track_stock ? o.stock_qty : "—" }],
  formHtml: (o) => `<div class="grid g2">
    ${field("name", "الاسم *", o.name, "required")}${field("sku", "الرمز", o.sku)}
    ${field("barcode", "الباركود", o.barcode, 'dir="ltr"')}<div></div>
    ${field("unit_price", "سعر البيع (قبل الضريبة)", o.unit_price ?? 0, 'type="number" step="0.01" min="0"')}
    ${field("cost", "التكلفة", o.cost ?? 0, 'type="number" step="0.01" min="0"')}
    <div><label>فئة الضريبة</label><select name="tax_category">${Object.entries(META.tax_categories).map(([k, v]) => `<option value="${k}" ${o.tax_category === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
    <div><label>سبب الإعفاء (لغير الخاضع)</label><select name="exemption_code"><option value="">—</option>${Object.entries(META.exemption_reasons).map(([k, v]) => `<option value="${k}" ${o.exemption_code === k ? "selected" : ""}>${k} - ${esc(v)}</option>`).join("")}</select></div>
    <div><label>الوحدة</label><select name="unit_code">${[["PCE", "قطعة"], ["KGM", "كيلوغرام"], ["LTR", "لتر"], ["MTR", "متر"], ["HUR", "ساعة"], ["DAY", "يوم"], ["E48", "خدمة"]].map(([k, v]) => `<option value="${k}" ${o.unit_code === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
    <div><label><input type="checkbox" name="track_stock" ${o.track_stock ? "checked" : ""} style="width:auto"> تتبع المخزون</label>
      <input name="stock_qty" type="number" step="0.001" value="${o.stock_qty ?? 0}"></div></div>`,
  toBody: (d) => ({ ...d, tax_percent: d.tax_category === "S" ? 15 : 0 }),
});

const pageSuppliers = crudPage({
  title: "الموردون", path: "suppliers", excel: "suppliers",
  columns: [{ key: "name", label: "الاسم" }, { key: "vat_number", label: "الرقم الضريبي" }, { key: "city", label: "المدينة" }, { key: "phone", label: "الجوال" },
    { label: "مدة السداد", render: (o) => `${o.payment_terms_days} يومًا` }, { label: "الرصيد المستحق له", num: true, render: (o) => `<strong>${money(o.balance)}</strong>` }],
  rowActions: (o) => can("sales") ? `<a class="btn sm" href="#/statement/supplier/${o.id}">كشف حساب</a>` : "",
  formHtml: (o) => `<div class="grid g2">
    ${field("name", "الاسم *", o.name, "required")}${field("vat_number", "الرقم الضريبي", o.vat_number, 'maxlength="15"')}
    ${field("crn", "السجل التجاري", o.crn)}${field("payment_terms_days", "مدة السداد (أيام)", o.payment_terms_days ?? 30, 'type="number" min="0"')}
    ${field("street", "الشارع", o.street)}${field("building_number", "رقم المبنى", o.building_number, 'maxlength="4"')}
    ${field("district", "الحي", o.district)}${field("city", "المدينة", o.city)}
    ${field("postal_code", "الرمز البريدي", o.postal_code)}${field("country", "الدولة", o.country || "SA", 'maxlength="2"')}
    ${field("phone", "الجوال", o.phone)}${field("email", "البريد الإلكتروني", o.email, 'type="email"')}</div>`,
  toBody: (d) => ({ ...d, payment_terms_days: Number(d.payment_terms_days || 0) }),
});

function importModal(entity, title, onDone) {
  modal(`<h2>استيراد ${title} من Excel</h2>
    <ol class="muted" style="line-height:1.9">
      <li>نزّل <a href="/api/excel/${entity}/template">النموذج الجاهز</a> واملأه، أو استخدم ملفك (بنفس عناوين الأعمدة).</li>
      <li>اختر الملف ثم اضغط «فحص» لمراجعة الأخطاء قبل الحفظ.</li>
      <li>السجلات الموجودة مسبقًا (بنفس الرقم الضريبي أو الاسم${entity === "products" ? " أو الرمز/الباركود" : ""}) تُحدّث ولا تتكرر.</li>
    </ol>
    <input type="file" id="impFile" accept=".xlsx,.csv">
    <div id="impRes" style="margin-top:12px"></div>
    <div class="row-actions" style="margin-top:12px"><button class="btn" id="impCheck">فحص</button>
      <button class="btn primary hidden" id="impGo">استيراد</button><button class="btn" onclick="closeModal()">إغلاق</button></div>`);
  const send = async (dry) => {
    const f = $("#impFile").files[0];
    if (!f) return toast("اختر ملفًا");
    const fd = new FormData(); fd.append("file", f);
    const res = await fetch(`/api/excel/${entity}/import?dry_run=${dry}`, { method: "POST", body: fd });
    const r = await res.json();
    if (!res.ok) { $("#impRes").innerHTML = errBox(r.errors || [r.detail || "خطأ"]); return; }
    if (r.errors?.length) {
      $("#impRes").innerHTML = `<div class="alert bad"><strong>يوجد ${r.errors.length} صف به أخطاء:</strong><ul>${r.errors.slice(0, 30).map((e) =>
        `<li>الصف ${e.row}: ${e.messages.map(esc).join("، ")}</li>`).join("")}</ul></div>`;
      $("#impGo").classList.add("hidden");
    } else if (dry) {
      $("#impRes").innerHTML = `<div class="alert ok">الملف سليم: ${r.valid} سجل جاهز للاستيراد.</div>`;
      $("#impGo").classList.remove("hidden");
    } else {
      $("#impRes").innerHTML = `<div class="alert ok">تم الاستيراد: ${r.created} جديد، ${r.updated} محدّث.</div>`;
      $("#impGo").classList.add("hidden"); onDone();
    }
  };
  $("#impCheck").onclick = () => send(true);
  $("#impGo").onclick = () => send(false);
  $("#impFile").onchange = () => { $("#impGo").classList.add("hidden"); $("#impRes").innerHTML = ""; };
}

// ------------------------------------------------------------ المشتريات
async function pagePurchases() {
  const [list, accounts, suppliers] = await Promise.all([api("/api/purchases"), api("/api/accounts"), api("/api/suppliers")]);
  const expAcc = accounts.filter((a) => a.type === "expense" || a.type === "asset");
  app.innerHTML = `
    <div class="toolbar"><h1>المشتريات والمصروفات</h1></div>
    <div class="card"><h2>تسجيل فاتورة مشتريات / مصروف</h2><div id="pErr"></div>
      <form id="pForm" class="grid g4">
        ${field("date", "التاريخ", today(), 'type="date" required')}
        <div><label>المورد</label><select name="supplier_id"><option value="">— مورد غير مسجل —</option>
          ${suppliers.map((x) => `<option value="${x.id}">${esc(x.name)}</option>`).join("")}</select></div>
        <div id="supName">${field("supplier_name", "اسم المورد", "")}</div>
        ${field("supplier_vat", "الرقم الضريبي للمورد", "", 'maxlength="15"')}${field("reference", "رقم فاتورة المورد")}
        <div><label>الحساب</label><select name="account_id">${expAcc.map((a) => `<option value="${a.id}" ${a.code === "5206" ? "selected" : ""}>${a.code} ${esc(a.name)}</option>`).join("")}</select></div>
        ${field("net", "المبلغ قبل الضريبة", "0", 'type="number" step="0.01" min="0" id="pNet"')}
        ${field("vat", "ضريبة المدخلات", "0", 'type="number" step="0.01" min="0" id="pVat"')}
        <div><label><input type="checkbox" name="paid" checked style="width:auto"> مدفوعة نقدًا</label></div>
        <div class="credit-only hidden">${field("due_date", "تاريخ الاستحقاق (اختياري)", "", 'type="date"')}</div>
        <div style="grid-column: 1 / -1">${field("description", "البيان")}</div>
        <div><button class="btn primary">حفظ</button></div>
      </form></div>
    <div class="card table-wrap"><table>
      <thead><tr><th>التاريخ</th><th>المورد</th><th>المرجع</th><th>الحساب</th><th class="num">الصافي</th><th class="num">الضريبة</th><th class="num">الإجمالي</th><th>السداد</th><th></th></tr></thead>
      <tbody>${list.map((p) => `<tr><td>${p.date}</td><td>${esc(p.supplier_name)}</td><td>${esc(p.reference)}</td><td>${esc(p.account_name)}</td>
        <td class="num">${money(p.net)}</td><td class="num">${money(p.vat)}</td><td class="num">${money(p.total)}</td>
        <td>${pbadge(p.payment_state)}${p.payment_state === "partial" ? `<div class="muted" style="font-size:12px">المتبقي ${money(p.outstanding)}</div>` : ""}</td>
        <td>${p.outstanding > 0 && p.supplier_id && can("sales") ? `<button class="btn sm" data-pay="${p.supplier_id}">سداد</button>` : ""}</td></tr>`).join("") || `<tr><td colspan="9" class="muted">لا توجد مشتريات</td></tr>`}</tbody>
    </table></div>`;
  const pf = $("#pForm");
  pf.supplier_id.onchange = () => $("#supName").classList.toggle("hidden", !!pf.supplier_id.value);
  pf.paid.onchange = () => $(".credit-only", pf).classList.toggle("hidden", pf.paid.checked);
  app.querySelectorAll("[data-pay]").forEach((b) => b.onclick = () => voucherModal("payment", { partyId: Number(b.dataset.pay), onDone: pagePurchases }));
  $("#pNet").oninput = () => { $("#pVat").value = (Math.round(Number($("#pNet").value) * 15) / 100).toFixed(2); };
  $("#pForm").onsubmit = async (e) => {
    e.preventDefault();
    const d = formData(e.target);
    const body = { ...d, account_id: Number(d.account_id), supplier_id: d.supplier_id ? Number(d.supplier_id) : null, due_date: d.due_date || null };
    try { await api("/api/purchases", { method: "POST", body }); toast("تم الحفظ وترحيل القيد"); pagePurchases(); }
    catch (err) { $("#pErr").innerHTML = errBox(err.errors); }
  };
}

// ------------------------------------------------------------ القيود ودليل الحسابات
async function pageJournal() {
  const [list, accounts] = await Promise.all([api("/api/journal"), api("/api/accounts")]);
  const accOpts = accounts.map((a) => `<option value="${a.id}">${a.code} ${esc(a.name)}</option>`).join("");
  app.innerHTML = `
    <div class="toolbar"><h1>القيود اليومية</h1><button class="btn primary" id="newJ">+ قيد يدوي</button></div>
    <div class="card table-wrap"><table>
      <thead><tr><th>#</th><th>التاريخ</th><th>البيان</th><th>الحساب</th><th class="num">مدين</th><th class="num">دائن</th></tr></thead>
      <tbody>${list.map((e) => e.lines.map((l, i) => `<tr>
        ${i === 0 ? `<td rowspan="${e.lines.length}">${e.id}</td><td rowspan="${e.lines.length}">${e.date}</td><td rowspan="${e.lines.length}">${esc(e.description)}</td>` : ""}
        <td>${esc(l.account)}</td><td class="num">${l.debit ? money(l.debit) : ""}</td><td class="num">${l.credit ? money(l.credit) : ""}</td></tr>`).join("")).join("")
        || `<tr><td colspan="6" class="muted">لا توجد قيود</td></tr>`}</tbody>
    </table></div>`;
  $("#newJ").onclick = () => {
    const lineRow = () => `<tr><td><select class="j-acc">${accOpts}</select></td><td><input class="j-d" type="number" step="0.01" min="0" value="0"></td><td><input class="j-c" type="number" step="0.01" min="0" value="0"></td></tr>`;
    modal(`<h2>قيد يدوي</h2><div id="mErr"></div><form id="jForm"><div class="grid g2">${field("date", "التاريخ", today(), 'type="date"')}${field("description", "البيان", "", "required")}</div>
      <table style="margin-top:12px"><thead><tr><th>الحساب</th><th>مدين</th><th>دائن</th></tr></thead><tbody id="jl">${lineRow()}${lineRow()}</tbody></table>
      <div class="row-actions" style="margin-top:12px"><button type="button" class="btn sm" id="jAdd">+ سطر</button></div>
      <div class="row-actions" style="margin-top:16px"><button class="btn primary">ترحيل</button><button type="button" class="btn" onclick="closeModal()">إلغاء</button></div></form>`);
    $("#jAdd").onclick = () => $("#jl").insertAdjacentHTML("beforeend", lineRow());
    $("#jForm").onsubmit = async (e) => {
      e.preventDefault();
      const lines = [...$("#jl").children].map((tr) => ({ account_id: Number($(".j-acc", tr).value), debit: Number($(".j-d", tr).value), credit: Number($(".j-c", tr).value) }))
        .filter((l) => l.debit || l.credit);
      try { await api("/api/journal", { method: "POST", body: { date: e.target.date.value, description: e.target.description.value, lines } }); closeModal(); pageJournal(); }
      catch (err) { $("#mErr").innerHTML = errBox(err.errors); }
    };
  };
}

async function pageAccounts() {
  const list = await api("/api/accounts");
  app.innerHTML = `
    <div class="toolbar"><h1>دليل الحسابات</h1></div>
    <div class="card"><form id="aForm" class="grid g4">${field("code", "رمز الحساب", "", "required")}${field("name", "اسم الحساب", "", "required")}
      <div><label>النوع</label><select name="type">${Object.entries(ACC_TYPES).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></div>
      <div style="align-self:end"><button class="btn primary">إضافة حساب</button></div></form><div id="aErr"></div></div>
    <div class="card table-wrap"><table><thead><tr><th>الرمز</th><th>الحساب</th><th>النوع</th><th></th></tr></thead>
      <tbody>${list.map((a) => `<tr><td>${esc(a.code)}</td><td>${esc(a.name)}</td><td>${ACC_TYPES[a.type]}</td>
        <td>${can("reports") ? `<a class="btn sm" href="#/ledger/${a.id}">كشف حساب</a>` : ""}</td></tr>`).join("")}</tbody></table></div>`;
  $("#aForm").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/accounts", { method: "POST", body: formData(e.target) }); pageAccounts(); }
    catch (err) { $("#aErr").innerHTML = errBox(err.errors); }
  };
}

// ------------------------------------------------------------ التقارير
async function pageReports(tab = "tb", opts = {}) {
  const y = new Date().getFullYear(), m = new Date().getMonth();
  const qStart = new Date(y, Math.floor(m / 3) * 3, 1);
  const defFrom = `${qStart.getFullYear()}-${String(qStart.getMonth() + 1).padStart(2, "0")}-01`;
  app.innerHTML = `
    <h1>التقارير</h1>
    <div class="tabs no-print">${[["tb", "ميزان المراجعة"], ["ledger", "كشف حساب (الأستاذ العام)"], ["is", "قائمة الدخل"], ["bs", "الميزانية العمومية"],
      ["sales", "تقرير المبيعات"], ["vat", "إقرار ضريبة القيمة المضافة"], ["ar", "أعمار ديون العملاء"], ["ap", "أعمار مستحقات الموردين"]]
      .map(([k, v]) => `<button data-tab="${k}" class="${k === tab ? "active" : ""}">${v}</button>`).join("")}</div>
    <div class="card no-print grid g4">
      ${tab === "ledger" ? `<div><label>الحساب</label><select id="rAcc">${(await api("/api/accounts")).map((a) => `<option value="${a.id}" ${opts.account == a.id ? "selected" : ""}>${a.code} ${esc(a.name)}</option>`).join("")}</select></div>` : ""}
      ${tab === "sales" ? `<div><label>التجميع حسب</label><select id="rGroup"><option value="customer">العميل</option><option value="product">المنتج/الخدمة</option><option value="month">الشهر</option></select></div>` : ""}
      ${field("from", "من", opts.from || (tab === "ledger" ? "" : defFrom), 'type="date" id="rFrom"')}${field("to", "إلى", opts.to || today(), 'type="date" id="rTo"')}
      <div style="align-self:end" class="row-actions"><button class="btn primary" id="rRun">عرض</button><button class="btn" onclick="print()">طباعة</button></div></div>
    <div id="report"></div>`;
  app.querySelectorAll("[data-tab]").forEach((b) => b.onclick = () => pageReports(b.dataset.tab));
  const SRC_LINK = { invoice: "invoice", voucher: "voucher" };
  const run = async () => {
    const f = $("#rFrom").value, t = $("#rTo").value, out = $("#report");
    if (tab === "vat") {
      const r = await api(`/api/reports/vat?date_from=${f}&date_to=${t}`);
      const s = r.sales, row = (n, label, c) => `<tr><td>${n}</td><td>${label}</td><td class="num">${money(c.sales)}</td><td class="num">${money(c.adjustments)}</td><td class="num">${money(c.vat)}</td></tr>`;
      out.innerHTML = `<div class="card table-wrap"><h2>إقرار ضريبة القيمة المضافة ${f} — ${t}</h2><table>
        <thead><tr><th>#</th><th>البند</th><th class="num">المبلغ</th><th class="num">التعديلات</th><th class="num">الضريبة</th></tr></thead><tbody>
        ${row(1, "المبيعات الخاضعة للنسبة الأساسية", s.standard)}${row(4, "المبيعات الخاضعة للنسبة الصفرية", s.zero_rated)}
        ${row(6, "المبيعات المعفاة", s.exempt)}${row("", "خارج نطاق الضريبة", s.out_of_scope)}
        <tr><td></td><td><strong>إجمالي المبيعات</strong></td><td class="num"><strong>${money(r.total_sales)}</strong></td><td></td><td class="num"><strong>${money(r.output_vat)}</strong></td></tr>
        <tr><td>7</td><td>المشتريات الخاضعة للنسبة الأساسية</td><td class="num">${money(r.purchases.net)}</td><td class="num">0.00</td><td class="num">${money(r.purchases.vat)}</td></tr>
        </tbody><tfoot><tr><td></td><td>صافي الضريبة المستحقة</td><td colspan="3" class="num">${money(r.net_vat_due)} ر.س</td></tr></tfoot></table>
        <p class="muted">تقرير مساعد لتعبئة الإقرار في بوابة الهيئة. راجع الأرقام مع محاسبك قبل التقديم.</p></div>`;
    } else if (tab === "ar" || tab === "ap") {
      const r = await api(`/api/reports/aging?kind=${tab === "ar" ? "customer" : "supplier"}&as_of=${t}`);
      const link = tab === "ar" ? "customer" : "supplier";
      out.innerHTML = `<div class="card table-wrap"><h2>${tab === "ar" ? "أعمار ديون العملاء" : "أعمار مستحقات الموردين"} حتى ${r.as_of}</h2><table>
        <thead><tr><th>${tab === "ar" ? "العميل" : "المورد"}</th>${r.buckets.map(([, l]) => `<th class="num">${l}</th>`).join("")}<th class="num">الإجمالي</th></tr></thead>
        <tbody>${r.rows.map((x) => `<tr><td><a href="#/statement/${link}/${x.id}">${esc(x.name)}</a></td>${r.buckets.map(([k]) => `<td class="num">${x[k] ? money(x[k]) : "—"}</td>`).join("")}<td class="num"><strong>${money(x.total)}</strong></td></tr>`).join("")
          || `<tr><td colspan="7" class="muted">لا توجد مبالغ مستحقة</td></tr>`}</tbody>
        <tfoot><tr><td>الإجمالي</td>${r.buckets.map(([k]) => `<td class="num">${money(r.totals[k])}</td>`).join("")}<td class="num">${money(r.totals.total)}</td></tr></tfoot></table>
        <p class="muted">الأعمار محسوبة من تاريخ الاستحقاق (أو تاريخ الفاتورة إن لم يُحدد).</p></div>`;
    } else if (tab === "tb") {
      const r = await api(`/api/reports/trial-balance?date_from=${f}&date_to=${t}`);
      const z = (v) => v ? money(v) : "—";
      const ok = Math.abs(r.total_balance_debit - r.total_balance_credit) < 0.005;
      out.innerHTML = `<div class="card table-wrap"><h2>ميزان المراجعة بالأرصدة والمجاميع ${f || "من البداية"} — ${t}</h2><table class="tb">
        <thead><tr><th rowspan="2">الرمز</th><th rowspan="2">الحساب</th><th colspan="2" class="c">رصيد أول المدة</th><th colspan="2" class="c">حركة الفترة</th><th colspan="2" class="c">رصيد آخر المدة</th></tr>
          <tr><th class="num">مدين</th><th class="num">دائن</th><th class="num">مدين</th><th class="num">دائن</th><th class="num">مدين</th><th class="num">دائن</th></tr></thead>
        <tbody>${r.rows.map((x) => `<tr><td>${x.code}</td><td><a href="#/ledger/${x.id}?from=${f}&to=${t}">${esc(x.name)}</a></td>
          <td class="num">${z(x.opening_debit)}</td><td class="num">${z(x.opening_credit)}</td><td class="num">${z(x.debit)}</td><td class="num">${z(x.credit)}</td>
          <td class="num"><strong>${z(x.balance_debit)}</strong></td><td class="num"><strong>${z(x.balance_credit)}</strong></td></tr>`).join("")
          || `<tr><td colspan="8" class="muted">لا توجد حركات</td></tr>`}</tbody>
        <tfoot><tr><td></td><td>الإجمالي</td><td class="num">${money(r.total_opening_debit)}</td><td class="num">${money(r.total_opening_credit)}</td>
          <td class="num">${money(r.total_debit)}</td><td class="num">${money(r.total_credit)}</td><td class="num">${money(r.total_balance_debit)}</td><td class="num">${money(r.total_balance_credit)}</td></tr></tfoot></table>
        <p class="${ok ? "alert ok" : "alert bad"}">${ok ? "الميزان متوازن ✓" : "الميزان غير متوازن"}</p>
        <p class="muted no-print">اضغط على اسم أي حساب لعرض كشف حسابه.</p></div>`;
    } else if (tab === "ledger") {
      const r = await api(`/api/reports/ledger?account_id=${$("#rAcc").value}&date_from=${f}&date_to=${t}`);
      const bal = (v) => v >= 0 ? `${money(v)} <small class="muted">مدين</small>` : `${money(-v)} <small class="muted">دائن</small>`;
      out.innerHTML = `<div class="card table-wrap"><h2>كشف حساب: ${esc(r.account.code)} ${esc(r.account.name)}</h2>
        <p class="muted">الفترة: ${f || "من البداية"} — ${t || "حتى اليوم"}</p><table>
        <thead><tr><th>التاريخ</th><th>رقم القيد</th><th>البيان</th><th class="num">مدين</th><th class="num">دائن</th><th class="num">الرصيد</th></tr></thead>
        <tbody><tr><td></td><td></td><td><strong>الرصيد الافتتاحي</strong></td><td></td><td></td><td class="num"><strong>${bal(r.opening_balance)}</strong></td></tr>
          ${r.rows.map((x) => `<tr><td>${x.date}</td><td>${x.entry_id}</td><td>${SRC_LINK[x.source] && x.source_id ? `<a href="#/${SRC_LINK[x.source]}/${x.source_id}">${esc(x.description)}</a>` : esc(x.description)}</td>
            <td class="num">${x.debit ? money(x.debit) : ""}</td><td class="num">${x.credit ? money(x.credit) : ""}</td><td class="num">${bal(x.balance)}</td></tr>`).join("")}</tbody>
        <tfoot><tr><td></td><td></td><td>الإجمالي / الرصيد الختامي</td><td class="num">${money(r.total_debit)}</td><td class="num">${money(r.total_credit)}</td><td class="num">${bal(r.closing_balance)}</td></tr></tfoot></table></div>`;
    } else if (tab === "sales") {
      const g = $("#rGroup").value;
      const r = await api(`/api/reports/sales?group=${g}&date_from=${f}&date_to=${t}`);
      const head = { customer: "العميل", product: "المنتج/الخدمة", month: "الشهر" }[g];
      out.innerHTML = `<div class="card table-wrap"><h2>تقرير المبيعات حسب ${head} ${f} — ${t}</h2><table>
        <thead><tr><th>${head}</th><th class="num">عدد الفواتير</th>${g === "product" ? `<th class="num">الكمية</th>` : ""}<th class="num">قبل الضريبة</th><th class="num">الضريبة</th><th class="num">الإجمالي</th></tr></thead>
        <tbody>${r.rows.map((x) => `<tr><td>${esc(x.label)}</td><td class="num">${x.count}</td>${g === "product" ? `<td class="num">${x.quantity}</td>` : ""}
          <td class="num">${money(x.net)}</td><td class="num">${money(x.vat)}</td><td class="num"><strong>${money(x.total)}</strong></td></tr>`).join("") || `<tr><td colspan="6" class="muted">لا توجد مبيعات</td></tr>`}</tbody>
        <tfoot><tr><td>الإجمالي</td><td></td>${g === "product" ? "<td></td>" : ""}<td class="num">${money(r.totals.net)}</td><td class="num">${money(r.totals.vat)}</td><td class="num">${money(r.totals.total)}</td></tr></tfoot></table>
        <p class="muted">صافي بعد خصم الإشعارات الدائنة، ويستثني الفواتير المرفوضة من الهيئة.</p></div>`;
      $("#rGroup").onchange = run;
    } else if (tab === "is") {
      const r = await api(`/api/reports/income-statement?date_from=${f}&date_to=${t}`);
      const sec = (title, rows, total) => `<tr><th colspan="2">${title}</th></tr>${rows.map((x) => `<tr><td>${esc(x.name)}</td><td class="num">${money(x.amount)}</td></tr>`).join("")}<tr><td><strong>إجمالي ${title}</strong></td><td class="num"><strong>${money(total)}</strong></td></tr>`;
      out.innerHTML = `<div class="card table-wrap"><h2>قائمة الدخل</h2><table>${sec("الإيرادات", r.revenue, r.total_revenue)}${sec("المصروفات", r.expenses, r.total_expenses)}
        <tfoot><tr><td>صافي الربح (الخسارة)</td><td class="num">${money(r.net_income)}</td></tr></tfoot></table></div>`;
    } else {
      const r = await api(`/api/reports/balance-sheet?date_to=${t}`);
      const sec = (title, rows, total) => `<tr><th colspan="2">${title}</th></tr>${rows.map((x) => `<tr><td>${esc(x.name)}</td><td class="num">${money(x.amount)}</td></tr>`).join("")}<tr><td><strong>إجمالي ${title}</strong></td><td class="num"><strong>${money(total)}</strong></td></tr>`;
      out.innerHTML = `<div class="card table-wrap"><h2>الميزانية العمومية حتى ${t}</h2><table>${sec("الأصول", r.asset, r.total_assets)}${sec("الخصوم", r.liability, r.total_liabilities)}${sec("حقوق الملكية", r.equity, r.total_equity)}</table>
        <p class="${r.balanced ? "alert ok" : "alert bad"}">${r.balanced ? "الميزانية متوازنة ✓" : "الميزانية غير متوازنة"}</p></div>`;
    }
  };
  $("#rRun").onclick = run;
  run();
}

// ------------------------------------------------------------ سندات القبض والصرف
const VKIND = { receipt: "سند قبض", payment: "سند صرف" };
const VMETHOD = { cash: "نقدًا", bank: "تحويل بنكي", card: "بطاقة" };

async function pageVouchers(kind = "receipt") {
  const list = await api(`/api/vouchers?kind=${kind}`);
  app.innerHTML = `
    <div class="toolbar"><h1>سندات القبض والصرف</h1>
      <div class="row-actions"><button class="btn primary" id="newV">+ ${VKIND[kind]} جديد</button></div></div>
    <div class="tabs"><button class="${kind === "receipt" ? "active" : ""}" data-k="receipt">سندات القبض (من العملاء)</button>
      <button class="${kind === "payment" ? "active" : ""}" data-k="payment">سندات الصرف (للموردين)</button></div>
    <div class="card table-wrap"><table>
      <thead><tr><th>الرقم</th><th>التاريخ</th><th>${kind === "receipt" ? "العميل" : "المورد"}</th><th>الطريقة</th><th class="num">المبلغ</th><th>الفواتير المسددة</th><th></th></tr></thead>
      <tbody>${list.map((v) => `<tr><td>${esc(v.number)}</td><td>${v.date}</td><td>${esc(v.party_name)}</td><td>${VMETHOD[v.method] || v.method}</td>
        <td class="num">${money(v.amount)}</td>
        <td>${v.allocations.map((a) => `${esc(a.number)} (${money(a.amount)})`).join("، ") || "—"}${v.unallocated > 0 ? ` <span class="badge b-info">دفعة مقدمة ${money(v.unallocated)}</span>` : ""}</td>
        <td><a class="btn sm" href="#/voucher/${v.id}">عرض وطباعة</a></td></tr>`).join("") || `<tr><td colspan="7" class="muted">لا توجد سندات</td></tr>`}</tbody>
    </table></div>`;
  app.querySelectorAll("[data-k]").forEach((b) => b.onclick = () => pageVouchers(b.dataset.k));
  $("#newV").onclick = () => voucherModal(kind, { onDone: () => pageVouchers(kind) });
}

async function voucherModal(kind, { partyId = null, onDone } = {}) {
  const isR = kind === "receipt";
  const parties = await api(isR ? "/api/customers" : "/api/suppliers");
  modal(`<h2>${VKIND[kind]} ${isR ? "من عميل" : "إلى مورد"}</h2><div id="mErr"></div>
    <form id="vForm" class="grid g2">
      <div><label>${isR ? "العميل" : "المورد"}</label><select name="party" required><option value="">— اختر —</option>
        ${parties.map((p) => `<option value="${p.id}" ${p.id === partyId ? "selected" : ""}>${esc(p.name)} (الرصيد ${money(p.balance)})</option>`).join("")}</select></div>
      ${field("date", "التاريخ", today(), 'type="date" required')}
      ${field("amount", "المبلغ", "", 'type="number" step="0.01" min="0.01" required id="vAmount"')}
      <div><label>طريقة الدفع</label><select name="method">${Object.entries(VMETHOD).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></div>
      ${field("reference", "المرجع (رقم الشيك/الحوالة)")}${field("notes", "ملاحظات")}
      <div style="grid-column:1/-1"><h3 style="margin:8px 0">توزيع المبلغ على الفواتير المستحقة</h3><div id="vDocs" class="muted">اختر ${isR ? "العميل" : "المورد"} لعرض فواتيره المستحقة</div></div>
      <div class="row-actions" style="grid-column:1/-1"><button class="btn primary">حفظ السند</button><button type="button" class="btn" onclick="closeModal()">إلغاء</button></div>
    </form>`);
  const f = $("#vForm");
  let docs = [];
  const fifo = () => {
    let rem = Number(f.amount.value || 0);
    document.querySelectorAll(".v-alloc").forEach((inp) => {
      const o = Number(inp.dataset.max), a = Math.min(rem, o);
      inp.value = a > 0 ? a.toFixed(2) : ""; rem = Math.round((rem - a) * 100) / 100;
    });
    sumUp();
  };
  const sumUp = () => {
    const tot = [...document.querySelectorAll(".v-alloc")].reduce((t, i) => t + Number(i.value || 0), 0);
    const rest = Number(f.amount.value || 0) - tot;
    const el = $("#vRest");
    if (el) el.innerHTML = rest > 0.004 ? `غير موزع: <strong>${money(rest)}</strong> (يُسجل دفعة مقدمة)` : rest < -0.004 ? `<span style="color:var(--bad)">التوزيع أكبر من المبلغ بـ ${money(-rest)}</span>` : "تم توزيع المبلغ بالكامل ✓";
  };
  const loadDocs = async () => {
    if (!f.party.value) { $("#vDocs").innerHTML = ""; return; }
    docs = await api(isR ? `/api/customers/${f.party.value}/open-invoices` : `/api/suppliers/${f.party.value}/open-purchases`);
    $("#vDocs").innerHTML = docs.length ? `<table><thead><tr><th>الفاتورة</th><th>التاريخ</th><th>الاستحقاق</th><th class="num">الإجمالي</th><th class="num">المتبقي</th><th style="width:130px">المسدد الآن</th></tr></thead>
      <tbody>${docs.map((d) => `<tr><td>${esc(d.number)}</td><td>${d.date}</td><td>${d.due_date || "—"}</td><td class="num">${money(d.total)}</td><td class="num">${money(d.outstanding)}</td>
        <td><input class="v-alloc" type="number" step="0.01" min="0" max="${d.outstanding}" data-id="${d.id}" data-max="${d.outstanding}"></td></tr>`).join("")}</tbody></table>
      <p id="vRest" class="muted"></p>` : `<p class="muted">لا توجد فواتير مستحقة؛ سيُسجل المبلغ دفعة مقدمة على الحساب.</p>`;
    if (!f.amount.value && docs.length) f.amount.value = docs.reduce((t, d) => t + d.outstanding, 0).toFixed(2);
    document.querySelectorAll(".v-alloc").forEach((i) => i.oninput = sumUp);
    fifo();
  };
  f.party.onchange = () => { f.amount.value = ""; loadDocs(); };
  f.amount.oninput = fifo;
  if (partyId) loadDocs();
  f.onsubmit = async (e) => {
    e.preventDefault();
    const d = formData(f);
    const allocations = [...document.querySelectorAll(".v-alloc")].filter((i) => Number(i.value) > 0).map((i) => ({ id: Number(i.dataset.id), amount: Number(i.value) }));
    const body = { kind, date: d.date, amount: Number(d.amount), method: d.method, reference: d.reference, notes: d.notes,
      [isR ? "customer_id" : "supplier_id"]: Number(d.party), allocations: docs.length ? allocations : null };
    try { const v = await api("/api/vouchers", { method: "POST", body }); closeModal(); toast(`تم حفظ ${v.number}`); onDone?.(); }
    catch (err) { $("#mErr").innerHTML = errBox(err.errors); }
  };
}

async function pageVoucher(id) {
  const v = await api(`/api/vouchers/${id}`);
  const c = v.company;
  app.innerHTML = `
    <div class="toolbar no-print"><h1>${VKIND[v.kind]} ${esc(v.number)}</h1>
      <div class="row-actions"><button class="btn primary" onclick="print()">طباعة</button><a class="btn" href="#/vouchers">رجوع</a></div></div>
    <div class="inv-paper" style="max-width:720px">
      <div class="inv-head"><div><h2>${VKIND[v.kind]}</h2><div class="muted">${esc(c.name)} — الرقم الضريبي ${esc(c.vat_number)}</div></div>
        <div class="kv"><span>رقم السند</span><span>${esc(v.number)}</span><span>التاريخ</span><span>${v.date}</span></div></div>
      <div class="kv" style="grid-template-columns:180px 1fr; font-size:15px; gap:10px">
        <span>${v.kind === "receipt" ? "استلمنا من" : "صرفنا إلى"}</span><strong>${esc(v.party_name)}</strong>
        <span>مبلغ وقدره</span><strong>${money(v.amount)} ر.س</strong>
        <span>طريقة الدفع</span><span>${VMETHOD[v.method] || v.method}${v.reference ? ` — مرجع ${esc(v.reference)}` : ""}</span>
        <span>وذلك عن</span><span>${v.allocations.length ? "سداد " + v.allocations.map((a) => `${esc(a.number)} (${money(a.amount)})`).join("، ") : "دفعة على الحساب"}${v.unallocated > 0 && v.allocations.length ? ` + دفعة مقدمة ${money(v.unallocated)}` : ""}</span>
        ${v.notes ? `<span>ملاحظات</span><span>${esc(v.notes)}</span>` : ""}
      </div>
      <div class="grid g2" style="margin-top:60px; text-align:center"><div>المستلم<br><br>..................</div><div>المحاسب<br><br>..................</div></div>
    </div>`;
}

// ------------------------------------------------------------ كشف الحساب
async function pageStatement() {
  const parts = location.hash.split("?")[0].split("/");          // #/statement/customer/5?from=..&to=..
  const kind = parts[2] === "supplier" ? "supplier" : "customer", id = parts[3];
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const qs = new URLSearchParams();
  if (params.get("from")) qs.set("date_from", params.get("from"));
  if (params.get("to")) qs.set("date_to", params.get("to"));
  const pid = id;
  const st = await api(`/api/${kind === "supplier" ? "suppliers" : "customers"}/${pid}/statement?${qs}`);
  const p = st.party, c = st.company;
  const SRC = { invoice: "invoice", voucher: "voucher" };
  app.innerHTML = `
    <div class="toolbar no-print"><h1>كشف حساب ${kind === "supplier" ? "مورد" : "عميل"}</h1>
      <div class="row-actions">
        <input type="date" id="sFrom" value="${params.get("from") || ""}" style="width:auto"><input type="date" id="sTo" value="${params.get("to") || ""}" style="width:auto">
        <button class="btn" id="sGo">عرض</button>
        ${kind === "customer" ? `<button class="btn primary" id="sPay">تسجيل تحصيل</button>` : `<button class="btn primary" id="sPay">تسجيل سداد</button>`}
        <button class="btn" onclick="print()">طباعة</button></div></div>
    <div class="inv-paper">
      <div class="inv-head"><div><h2>كشف حساب</h2><div class="kv">
        <span>${kind === "supplier" ? "المورد" : "العميل"}</span><strong>${esc(p.name)}</strong>
        ${p.vat_number ? `<span>الرقم الضريبي</span><span>${esc(p.vat_number)}</span>` : ""}
        <span>الفترة</span><span>${st.date_from || "من البداية"} — ${st.date_to || "حتى اليوم"}</span></div></div>
        <div class="muted" style="text-align:left">${esc(c.name)}<br>${esc(c.vat_number)}</div></div>
      <div class="table-wrap"><table>
        <thead><tr><th>التاريخ</th><th>البيان</th><th class="num">مدين</th><th class="num">دائن</th><th class="num">الرصيد</th></tr></thead>
        <tbody><tr><td></td><td><strong>الرصيد الافتتاحي</strong></td><td></td><td></td><td class="num"><strong>${money(st.opening_balance)}</strong></td></tr>
          ${st.rows.map((r) => `<tr><td>${r.date}</td><td>${SRC[r.source] && r.source_id ? `<a href="#/${SRC[r.source]}/${r.source_id}">${esc(r.description)}</a>` : esc(r.description)}</td>
            <td class="num">${r.debit ? money(r.debit) : ""}</td><td class="num">${r.credit ? money(r.credit) : ""}</td><td class="num">${money(r.balance)}</td></tr>`).join("")}</tbody>
        <tfoot><tr><td></td><td>الإجمالي / الرصيد الختامي</td><td class="num">${money(st.total_debit)}</td><td class="num">${money(st.total_credit)}</td><td class="num">${money(st.closing_balance)} ر.س</td></tr></tfoot>
      </table></div>
      <p class="muted">${kind === "supplier" ? "الرصيد الموجب = مستحق للمورد." : "الرصيد الموجب = مستحق على العميل."}</p>
    </div>`;
  $("#sGo").onclick = () => { location.hash = `#/statement/${kind}/${pid}?from=${$("#sFrom").value}&to=${$("#sTo").value}`; };
  $("#sPay").onclick = () => voucherModal(kind === "supplier" ? "payment" : "receipt", { partyId: Number(pid), onDone: router });
}

// ------------------------------------------------------------ عروض الأسعار
const QSTATUS = { draft: ["مسودة", "b-muted"], sent: ["مُرسل", "b-info"], accepted: ["مقبول", "b-ok"], rejected: ["مرفوض", "b-bad"], invoiced: ["تمت فوترته", "b-ok"] };
const qbadge = (s) => { const [t, c] = QSTATUS[s] || [s, "b-muted"]; return `<span class="badge ${c}">${t}</span>`; };

async function pageQuotations() {
  const list = await api("/api/quotations");
  app.innerHTML = `
    <div class="toolbar"><h1>عروض الأسعار</h1><a class="btn primary" href="#/quotation-form">+ عرض سعر جديد</a></div>
    <div class="card table-wrap"><table>
      <thead><tr><th>الرقم</th><th>العميل</th><th>التاريخ</th><th>صالح حتى</th><th class="num">الإجمالي</th><th>الحالة</th><th></th></tr></thead>
      <tbody>${list.map((q) => `<tr><td><a href="#/quotation/${q.id}">${esc(q.number)}</a></td><td>${esc(q.customer_name)}</td><td>${q.date}</td>
        <td>${q.valid_until || "—"}${q.valid_until && q.valid_until < today() && !["invoiced", "rejected"].includes(q.status) ? ` <span class="badge b-warn">منتهي</span>` : ""}</td>
        <td class="num">${money(q.total)}</td><td>${qbadge(q.status)}</td><td><a class="btn sm" href="#/quotation/${q.id}">عرض</a></td></tr>`).join("")
        || `<tr><td colspan="7" class="muted">لا توجد عروض أسعار</td></tr>`}</tbody>
    </table></div>`;
}

async function pageQuotationForm(id) {
  const [customers, products, q] = await Promise.all([api("/api/customers"), api("/api/products"), id ? api(`/api/quotations/${id}`) : null]);
  app.innerHTML = `
    <h1>${q ? `تعديل عرض السعر ${esc(q.number)}` : "عرض سعر جديد"}</h1><div id="errs"></div>
    <form id="qForm">
      <div class="card grid g4">
        <div><label>العميل</label><select name="customer_id"><option value="">— بدون عميل —</option>
          ${customers.map((c) => `<option value="${c.id}" ${q?.customer_id === c.id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select></div>
        ${field("date", "التاريخ", q?.date || today(), 'type="date"')}${field("valid_until", "صالح حتى", q?.valid_until || "", 'type="date"')}
        <div><label>الحالة</label><select name="status">${Object.entries(QSTATUS).filter(([k]) => k !== "invoiced").map(([k, [t]]) => `<option value="${k}" ${q?.status === k ? "selected" : ""}>${t}</option>`).join("")}</select></div>
        <div style="grid-column:1/-1">${field("notes", "ملاحظات", q?.notes || "")}</div>
        <div style="grid-column:1/-1"><label>الشروط والأحكام</label><textarea name="terms" rows="3">${esc(q?.terms || "الأسعار بالريال السعودي وتشمل ضريبة القيمة المضافة 15%.\nالعرض صالح للمدة المحددة أعلاه.")}</textarea></div>
      </div>
      <div class="card">
        <div class="toolbar"><h2>البنود</h2><button type="button" class="btn sm" id="addLine">+ إضافة بند</button></div>
        <div class="table-wrap"><table class="lines-table">
          <thead><tr><th style="width:24%">الصنف</th><th>الوصف</th><th style="width:90px">الكمية</th><th style="width:110px">السعر</th><th style="width:90px">خصم</th><th style="width:150px">الضريبة</th><th class="num">الإجمالي</th><th></th></tr></thead>
          <tbody id="qLines"></tbody></table></div>
        <div class="totals" id="qTotals"></div>
      </div>
      <div class="row-actions"><button class="btn primary" id="qSave">حفظ عرض السعر</button><a class="btn" href="#/quotations">إلغاء</a></div>
    </form>`;
  const read = mountLines("#qLines", "#qTotals", products, q?.lines || []);
  $("#addLine").onclick = () => read.add();
  $("#qForm").onsubmit = async (e) => {
    e.preventDefault();
    const d = formData(e.target);
    const body = { ...d, customer_id: d.customer_id ? Number(d.customer_id) : null, date: d.date || null, valid_until: d.valid_until || null, lines: read() };
    try { const r = await api(`/api/quotations${q ? "/" + q.id : ""}`, { method: q ? "PUT" : "POST", body }); toast(`تم حفظ ${r.number}`); location.hash = `#/quotation/${r.id}`; }
    catch (err) { $("#errs").innerHTML = errBox(err.errors); window.scrollTo(0, 0); }
  };
}

async function pageQuotation(id) {
  const [q, units] = await Promise.all([api(`/api/quotations/${id}`), api("/api/units")]);
  const c = q.company, cu = q.customer;
  app.innerHTML = `
    <div class="toolbar no-print"><h1>${esc(q.number)} ${qbadge(q.status)}</h1>
      <div class="row-actions">
        ${q.status !== "invoiced" ? `<button class="btn primary" id="convBtn">تحويل إلى فاتورة</button><a class="btn" href="#/quotation-form/${q.id}">تعديل</a>` : `<a class="btn primary" href="#/invoice/${q.invoice_id}">عرض الفاتورة</a>`}
        <button class="btn" onclick="print()">طباعة</button><a class="btn" href="#/quotations">رجوع</a></div></div>
    <div class="inv-paper">
      <div class="inv-head"><div><h2>عرض سعر</h2><div class="kv">
        <span>رقم العرض</span><span>${esc(q.number)}</span><span>التاريخ</span><span>${q.date}</span><span>صالح حتى</span><span>${q.valid_until || "—"}</span></div></div>
        <div style="text-align:left"><strong>${esc(c.name)}</strong><br>الرقم الضريبي ${esc(c.vat_number)}<br>${esc([c.street, c.district, c.city].filter(Boolean).join("، "))}</div></div>
      ${cu ? `<p><strong>السادة/</strong> ${esc(cu.name)}${cu.vat_number ? ` — الرقم الضريبي ${esc(cu.vat_number)}` : ""}</p>` : ""}
      <div class="table-wrap"><table>
        <thead><tr><th>#</th><th>البند</th><th class="num">الكمية</th><th class="num">السعر</th><th class="num">الخصم</th><th class="num">الصافي</th><th class="num">الضريبة</th><th class="num">الإجمالي</th></tr></thead>
        <tbody>${q.lines.map((l, i) => `<tr><td>${i + 1}</td><td>${esc(l.name)}</td><td class="num">${l.quantity}</td><td class="num">${money(l.unit_price)}</td><td class="num">${money(l.discount)}</td>
          <td class="num">${money(l.net)}</td><td class="num">${money(l.vat)}</td><td class="num">${money(l.net + l.vat)}</td></tr>`).join("")}</tbody></table></div>
      <div class="totals" style="margin-top:14px">
        <div><span>الإجمالي قبل الضريبة</span><span>${money(q.subtotal)}</span></div><div><span>ضريبة القيمة المضافة</span><span>${money(q.vat_total)}</span></div>
        <div class="grand"><span>الإجمالي</span><span>${money(q.total)} ر.س</span></div></div>
      ${q.notes ? `<p>${esc(q.notes)}</p>` : ""}${q.terms ? `<h3>الشروط والأحكام</h3><p style="white-space:pre-line">${esc(q.terms)}</p>` : ""}
    </div>`;
  const cb = $("#convBtn");
  if (cb) cb.onclick = () => {
    modal(`<h2>تحويل ${esc(q.number)} إلى فاتورة</h2><div id="mErr"></div><form id="cvForm" class="grid g2">
      <div><label>نوع الفاتورة</label><select name="subtype"><option value="standard" ${cu?.vat_number ? "selected" : ""}>ضريبية (B2B)</option><option value="simplified" ${cu?.vat_number ? "" : "selected"}>مبسطة (B2C)</option></select></div>
      <div><label>وحدة الفوترة</label><select name="egs_unit_id">${units.filter((u) => u.active).map((u) => `<option value="${u.id}">${esc(u.name)}</option>`).join("")}</select></div>
      <div><label>طريقة الدفع</label><select name="payment_means">${Object.entries(META.payment_means).map(([k, v]) => `<option value="${k}" ${k === "30" ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      <div><label><input type="checkbox" name="paid" style="width:auto"> مدفوعة (غير آجلة)</label></div>
      <div class="credit-only">${field("due_date", "تاريخ الاستحقاق (افتراضي 30 يومًا)", "", 'type="date"')}</div>
      <p class="muted" style="grid-column:1/-1">ستُصدر الفاتورة وتوقَّع وتُرسل للهيئة (إن كانت الوحدة مربوطة)، ولا يمكن التراجع عن ذلك.</p>
      <div class="row-actions" style="grid-column:1/-1"><button class="btn primary">إصدار الفاتورة</button><button type="button" class="btn" onclick="closeModal()">إلغاء</button></div></form>`);
    const f = $("#cvForm");
    f.paid.onchange = () => $(".credit-only", f).classList.toggle("hidden", f.paid.checked);
    f.onsubmit = async (e) => {
      e.preventDefault();
      const d = formData(f);
      try {
        const inv = await api(`/api/quotations/${q.id}/convert`, { method: "POST", body: { ...d, egs_unit_id: Number(d.egs_unit_id), due_date: d.due_date || null } });
        closeModal(); toast(`تم إصدار ${inv.number}`); location.hash = `#/invoice/${inv.id}`;
      } catch (err) { $("#mErr").innerHTML = errBox(err.errors); }
    };
  };
}

// ------------------------------------------------------------ الربط مع الهيئة والفروع
const UST = { not_started: ["غير مربوطة", "b-muted"], failed: ["فشل الربط", "b-bad"], active: ["مربوطة ونشطة", "b-ok"] };

async function pageZatca() {
  const [c, units] = await Promise.all([api("/api/company"), api("/api/units")]);
  app.innerHTML = `
    <h1>الإعدادات</h1>
    <p class="muted">بيانات المنشأة، ووحدات الفوترة، والربط مع هيئة الزكاة والضريبة والجمارك (فاتورة).</p>
    <div class="card"><h2>1. بيانات المنشأة (البائع)</h2><div id="cErr"></div>
      ${c.validation_errors.length ? `<div class="alert warn"><ul>${c.validation_errors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></div>` : ""}
      <form id="cForm" class="grid g3">
        ${field("name", "اسم المنشأة (كما في السجل)", c.name)}${field("vat_number", "الرقم الضريبي (15 رقمًا)", c.vat_number, 'maxlength="15"')}
        ${field("crn", "رقم السجل التجاري", c.crn)}${field("street", "الشارع", c.street)}
        ${field("building_number", "رقم المبنى (4 أرقام)", c.building_number, 'maxlength="4"')}${field("additional_number", "الرقم الإضافي", c.additional_number, 'maxlength="4"')}
        ${field("district", "الحي", c.district)}${field("city", "المدينة", c.city)}${field("postal_code", "الرمز البريدي (5 أرقام)", c.postal_code, 'maxlength="5"')}
        ${field("industry", "النشاط", c.industry)}
        <div style="align-self:end"><button class="btn primary">حفظ البيانات</button></div>
      </form></div>
    <div class="card">
      <div class="toolbar"><h2>2. وحدات الفوترة والربط مع الهيئة</h2><button class="btn" id="addUnit">+ وحدة جديدة</button></div>
      <p class="muted">لكل جهاز أو فرع يُصدر فواتير وحدةٌ مستقلة لها شهادتها من الهيئة، وتسلسل فواتيرها (ICV/PIH)، وبادئة ترقيم خاصة بها.</p>
      <div class="table-wrap"><table>
        <thead><tr><th>الوحدة</th><th>الفرع</th><th>البادئة</th><th class="num">عدد الفواتير</th><th>البيئة</th><th>الحالة</th><th></th></tr></thead>
        <tbody>${units.map((u) => { const [t, cl] = UST[u.onboarding_status] || [u.onboarding_status, "b-muted"];
          return `<tr><td>${esc(u.name)} ${u.active ? "" : `<span class="badge b-muted">معطلة</span>`}</td><td>${esc(u.branch_name)}</td><td>${esc(u.invoice_prefix)}</td>
          <td class="num">${u.icv}</td><td>${u.onboarding_status === "not_started" ? "—" : esc(u.environment_label)}</td><td><span class="badge ${cl}">${t}</span></td>
          <td class="row-actions"><button class="btn sm primary" data-onb="${u.id}">${u.onboarding_status === "active" ? "إعادة الربط" : "ربط بالهيئة"}</button>
            <button class="btn sm" data-edit="${u.id}">تعديل</button></td></tr>`; }).join("")}</tbody>
      </table></div>
    </div>`;
  $("#cForm").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/company", { method: "PUT", body: formData(e.target) }); toast("تم حفظ بيانات المنشأة"); pageZatca(); }
    catch (err) { $("#cErr").innerHTML = errBox(err.errors); }
  };
  const unitForm = (u = {}) => {
    modal(`<h2>${u.id ? "تعديل وحدة" : "وحدة فوترة جديدة"}</h2><div id="mErr"></div><form id="uForm" class="grid g2">
      ${field("name", "اسم الوحدة (مثل: كاشير 1)", u.name, "required")}${field("branch_name", "اسم الفرع", u.branch_name || "الفرع الرئيسي", "required")}
      ${field("city", "المدينة", u.city)}${field("invoice_prefix", "بادئة الترقيم (إنجليزي)", u.invoice_prefix || "", 'required maxlength="10" dir="ltr"')}
      <div><label><input type="checkbox" name="active" ${u.active === false ? "" : "checked"} style="width:auto"> مفعّلة</label></div>
      <div class="row-actions" style="grid-column:1/-1"><button class="btn primary">حفظ</button><button type="button" class="btn" onclick="closeModal()">إلغاء</button></div></form>`);
    $("#uForm").onsubmit = async (e) => {
      e.preventDefault();
      try { await api(`/api/units${u.id ? "/" + u.id : ""}`, { method: u.id ? "PUT" : "POST", body: formData(e.target) }); closeModal(); pageZatca(); }
      catch (err) { $("#mErr").innerHTML = errBox(err.errors); }
    };
  };
  $("#addUnit").onclick = () => unitForm();
  app.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => unitForm(units.find((u) => u.id == b.dataset.edit)));
  app.querySelectorAll("[data-onb]").forEach((b) => b.onclick = () => onboardModal(units.find((u) => u.id == b.dataset.onb), c));
}

function onboardModal(u, c) {
  modal(`<h2>ربط «${esc(u.name)}» بالهيئة</h2>
    ${c.validation_errors.length ? `<div class="alert warn">أكمل بيانات المنشأة أولًا.</div>` : ""}
    <p class="muted">ينشئ النظام مفتاحًا خاصًا وطلب شهادة، ثم يحصل على شهادة الامتثال، ويجتاز فحوصات الامتثال الستة، ثم يحصل على شهادة الإنتاج.</p>
    <div class="grid g2">
      <div><label>البيئة</label><select id="env">${Object.entries(META.environments).map(([k, v]) => `<option value="${k}" ${u.environment === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      <div><label>رمز OTP</label><input id="otp" placeholder="6 أرقام من بوابة فاتورة" inputmode="numeric" maxlength="6"></div>
    </div>
    <div class="alert info" style="margin-top:12px" id="envHint"></div>
    <div id="onbLog">${renderLog(u.onboarding_log)}</div>
    <div class="row-actions" style="margin-top:12px"><button class="btn primary" id="onbBtn" ${c.validation_errors.length ? "disabled" : ""}>بدء الربط</button>
      <button class="btn" onclick="closeModal(); pageZatca()">إغلاق</button></div>`);
  const hint = () => {
    const e = $("#env").value;
    $("#envHint").innerHTML = e === "sandbox"
      ? "بيئة المطورين للتجربة فقط: رمز OTP ثابت ويُملأ تلقائيًا. الفواتير لا تُحسب رسميًا."
      : `استخرج رمز OTP من ${e === "simulation" ? "<strong>بوابة المحاكاة</strong>" : "<strong>بوابة فاتورة</strong>"} (fatoora.zatca.gov.sa) ← «تسجيل جهاز جديد»، ثم حدد عدد الأجهزة. الرمز صالح لمدة ساعة.
         ${e === "production" ? "<br><strong>تنبيه:</strong> بيئة الإنتاج تُصدر فواتير ذات أثر قانوني." : ""}`;
  };
  $("#env").onchange = hint; hint();
  $("#onbBtn").onclick = async () => {
    const env = $("#env").value;
    if (env === "production" && !confirm("سيتم الربط مع بيئة الإنتاج الرسمية. هل أنت متأكد؟")) return;
    $("#onbBtn").disabled = true; $("#onbLog").innerHTML = `<p class="muted">جارٍ التواصل مع الهيئة… قد يستغرق ذلك دقيقة.</p>`;
    try {
      const r = await api(`/api/units/${u.id}/onboarding`, { method: "POST", body: { environment: env, otp: $("#otp").value || null } });
      $("#onbLog").innerHTML = (r.status === "active" ? `<div class="alert ok">تم الربط بنجاح ✓</div>` : `<div class="alert bad">فشل الربط</div>`) + renderLog(r.log);
      loadUser();
    } catch (err) { $("#onbLog").innerHTML = errBox(err.errors); }
    $("#onbBtn").disabled = false;
  };
}
function renderLog(log) {
  if (!log?.length) return "";
  return `<h3>سجل آخر عملية ربط</h3><ul class="steps">${log.map((s) => `<li class="${s.ok ? "ok" : "fail"}">${esc(s.step)}
    ${s.detail ? `<pre class="json">${esc(typeof s.detail === "string" ? s.detail : JSON.stringify(s.detail, null, 2))}</pre>` : ""}</li>`).join("")}</ul>`;
}

// ------------------------------------------------------------ نقطة البيع
const cart = [];
async function pagePos() {
  const products = await api("/api/products");
  const units = await api("/api/units");
  const unit = units.find((u) => u.id === ME.egs_unit_id) || units.find((u) => u.active);
  app.innerHTML = `
    <div class="toolbar"><h1>نقطة البيع</h1><span class="muted">${esc(unit?.name || "")} — ${esc(unit?.branch_name || "")}
      ${unit && unit.onboarding_status !== "active" ? ` <span class="badge b-warn">غير مربوطة بالهيئة</span>` : ""}</span></div>
    <div class="pos">
      <div>
        <input id="posSearch" placeholder="ابحث بالاسم أو امسح الباركود ثم Enter" autofocus style="margin-bottom:12px; font-size:16px; padding:12px">
        <div class="pos-grid" id="posGrid"></div>
      </div>
      <div class="card cart">
        <h2>السلة</h2>
        <div id="cartLines"></div>
        <div class="big-total" id="cartTotal">0.00</div>
        <div class="muted" id="cartVat" style="text-align:center"></div>
        <div class="grid g2" style="margin-top:10px">
          <div><label>المبلغ المستلم</label><input id="tendered" type="number" step="0.01" min="0" inputmode="decimal"></div>
          <div><label>الباقي</label><div class="big-total" id="change" style="font-size:20px; margin:6px 0">—</div></div>
        </div>
        <div class="pay-btns">
          <button class="btn primary" data-pay="10">دفع نقدًا</button>
          <button class="btn" data-pay="48">بطاقة (مدى)</button>
        </div>
        <button class="btn" id="clearCart" style="width:100%; justify-content:center; margin-top:8px">إفراغ السلة</button>
        <div id="posErr" style="margin-top:10px"></div>
      </div>
    </div>`;
  const r2 = (n) => Math.round((n + Number.EPSILON) * 100) / 100;
  const totals = () => cart.reduce((t, l) => { const net = r2(l.qty * l.price), vat = r2(net * l.pct / 100); t.net += net; t.vat += vat; return t; }, { net: 0, vat: 0 });
  const renderGrid = (q = "") => {
    const ql = q.trim().toLowerCase();
    $("#posGrid").innerHTML = products.filter((p) => !ql || p.name.toLowerCase().includes(ql) || p.sku.toLowerCase() === ql || p.barcode === q.trim())
      .map((p) => `<button class="pos-item" data-add="${p.id}"><strong>${esc(p.name)}</strong><span>${money(p.unit_price * (1 + (p.tax_category === "S" ? p.tax_percent : 0) / 100))}</span>
        ${p.track_stock ? `<div class="muted" style="font-size:12px">المخزون: ${p.stock_qty}</div>` : ""}</button>`).join("")
      || `<p class="muted">لا توجد منتجات مطابقة${can("masters") ? ` — <a href="#/products">أضف منتجات</a>` : ""}</p>`;
    $("#posGrid").querySelectorAll("[data-add]").forEach((b) => b.onclick = () => add(products.find((p) => p.id == b.dataset.add)));
  };
  const add = (p) => {
    const l = cart.find((x) => x.id === p.id);
    if (l) l.qty += 1; else cart.push({ id: p.id, name: p.name, price: Number(p.unit_price), qty: 1, pct: p.tax_category === "S" ? Number(p.tax_percent) : 0 });
    renderCart();
  };
  const renderCart = () => {
    $("#cartLines").innerHTML = cart.map((l, i) => `<div class="cart-line"><div>${esc(l.name)}<div class="muted" style="font-size:12px">${money(l.price * (1 + l.pct / 100))}</div></div>
      <span class="qty"><button data-dec="${i}">−</button><strong>${l.qty}</strong><button data-inc="${i}">+</button></span>
      <strong>${money(r2(l.qty * l.price) * (1 + l.pct / 100))}</strong></div>`).join("") || `<p class="muted">السلة فارغة</p>`;
    const t = totals();
    $("#cartTotal").textContent = money(t.net + t.vat) + " ر.س";
    $("#cartVat").textContent = cart.length ? `منها ضريبة ${money(t.vat)}` : "";
    const tend = Number($("#tendered").value);
    $("#change").textContent = tend ? money(tend - (t.net + t.vat)) : "—";
    $("#cartLines").querySelectorAll("[data-inc]").forEach((b) => b.onclick = () => { cart[b.dataset.inc].qty++; renderCart(); });
    $("#cartLines").querySelectorAll("[data-dec]").forEach((b) => b.onclick = () => { const l = cart[b.dataset.dec]; l.qty--; if (l.qty <= 0) cart.splice(b.dataset.dec, 1); renderCart(); });
  };
  $("#posSearch").oninput = (e) => renderGrid(e.target.value);
  $("#posSearch").onkeydown = (e) => {
    if (e.key !== "Enter") return;
    const q = e.target.value.trim();
    const p = products.find((x) => (x.barcode && x.barcode === q) || (x.sku && x.sku.toLowerCase() === q.toLowerCase()));
    if (p) { add(p); e.target.value = ""; renderGrid(); }
  };
  $("#tendered").oninput = renderCart;
  $("#clearCart").onclick = () => { cart.length = 0; $("#tendered").value = ""; renderCart(); };
  app.querySelectorAll("[data-pay]").forEach((b) => b.onclick = async () => {
    if (!cart.length) return toast("السلة فارغة");
    const t = totals(), tend = Number($("#tendered").value);
    if (b.dataset.pay === "10" && tend && tend < r2(t.net + t.vat)) return toast("المبلغ المستلم أقل من الإجمالي");
    app.querySelectorAll("[data-pay]").forEach((x) => x.disabled = true);
    try {
      const inv = await api("/api/invoices", { method: "POST", body: { subtype: "simplified", payment_means: b.dataset.pay, paid: true,
        egs_unit_id: unit?.id, amount_tendered: tend || null,
        lines: cart.map((l) => ({ product_id: l.id, name: l.name, quantity: l.qty, unit_price: l.price })) } });
      cart.length = 0;
      window.open(`/#/receipt/${inv.id}?print=1`, "_blank", "width=420,height=700");
      toast(`تم إصدار ${inv.number} — ${STATUS[inv.status]?.[0]}`);
      pagePos();
    } catch (err) { $("#posErr").innerHTML = errBox(err.errors); app.querySelectorAll("[data-pay]").forEach((x) => x.disabled = false); }
  });
  renderGrid(); renderCart();
}

// ------------------------------------------------------------ الإيصال الحراري
async function pageReceipt(arg) {
  const [id, query] = (arg || "").split("?");
  const inv = await api(`/api/invoices/${id}`);
  const c = inv.company;
  document.body.classList.add("receipt-mode");
  app.innerHTML = `
    <div class="receipt">
      <h2>${esc(c.name)}</h2>
      <div class="c">الرقم الضريبي: ${esc(c.vat_number)}</div>
      <div class="c">${esc([c.street, c.district, c.city].filter(Boolean).join("، "))}</div>
      <hr><div class="c"><strong>${inv.doc_type === "credit" ? "إشعار دائن" : "فاتورة ضريبية مبسطة"}</strong></div>
      <div>رقم: ${esc(inv.number)}</div><div>التاريخ: ${inv.issue_date} ${inv.issue_time}</div>
      <hr><table style="width:100%"><thead><tr><th>الصنف</th><th class="num">الكمية</th><th class="num">المبلغ</th></tr></thead>
      <tbody>${inv.lines.map((l) => `<tr><td>${esc(l.name)}</td><td class="num">${l.quantity}</td><td class="num">${money(l.net + l.vat)}</td></tr>`).join("")}</tbody></table>
      <hr><table style="width:100%">
        <tr><td>الإجمالي بدون ضريبة</td><td class="num">${money(inv.subtotal)}</td></tr>
        <tr><td>ضريبة القيمة المضافة 15%</td><td class="num">${money(inv.vat_total)}</td></tr>
        <tr><td><strong>الإجمالي</strong></td><td class="num"><strong>${money(inv.total)} ر.س</strong></td></tr>
        ${inv.amount_tendered ? `<tr><td>المستلم</td><td class="num">${money(inv.amount_tendered)}</td></tr><tr><td>الباقي</td><td class="num">${money(inv.amount_tendered - inv.total)}</td></tr>` : ""}
        <tr><td>طريقة الدفع</td><td class="num">${esc(META.payment_means[inv.payment_means] || "")}</td></tr>
      </table>
      <img class="qr" src="/api/invoices/${inv.id}/qr.png" alt="QR">
      <div class="c">شكرًا لزيارتكم</div>
      <div class="row-actions no-print" style="justify-content:center; margin-top:12px">
        <button class="btn primary" onclick="print()">طباعة</button><button class="btn" onclick="history.length > 1 ? history.back() : close()">رجوع</button></div>
    </div>`;
  if (query?.includes("print=1")) { const img = $(".receipt .qr"); const go = () => setTimeout(() => print(), 200); img.complete ? go() : (img.onload = go); }
}

// ------------------------------------------------------------ المستخدمون
async function pageUsers(tab = "users") {
  const [users, units] = await Promise.all([api("/api/users"), api("/api/units")]);
  app.innerHTML = `
    <div class="toolbar"><h1>المستخدمون والصلاحيات</h1><button class="btn primary" id="addUser">+ مستخدم جديد</button></div>
    <div class="tabs"><button class="${tab === "users" ? "active" : ""}" data-tab="users">المستخدمون</button><button class="${tab === "audit" ? "active" : ""}" data-tab="audit">سجل العمليات</button></div>
    <div id="uBody"></div>`;
  app.querySelectorAll("[data-tab]").forEach((b) => b.onclick = () => pageUsers(b.dataset.tab));
  const unitName = (id) => units.find((u) => u.id === id)?.name || "—";
  if (tab === "audit") {
    const log = await api("/api/audit");
    $("#uBody").innerHTML = `<div class="card table-wrap"><table><thead><tr><th>الوقت</th><th>المستخدم</th><th>العملية</th><th>التفاصيل</th></tr></thead>
      <tbody>${log.map((a) => `<tr><td>${a.at.replace("T", " ").slice(0, 19)}</td><td dir="ltr" style="text-align:right">${esc(a.username)}</td><td dir="ltr" style="text-align:right">${esc(a.action)}</td><td>${esc(a.details)}</td></tr>`).join("")}</tbody></table></div>`;
  } else {
    $("#uBody").innerHTML = `<div class="card table-wrap"><table><thead><tr><th>البريد الإلكتروني</th><th>الاسم</th><th>الدور</th><th>وحدة الفوترة</th><th>الحالة</th><th></th></tr></thead>
      <tbody>${users.map((u) => `<tr><td dir="ltr" style="text-align:right">${esc(u.email)}</td><td>${esc(u.full_name)}</td><td>${esc(u.role_name)}</td><td>${esc(unitName(u.egs_unit_id))}</td>
        <td>${u.active ? `<span class="badge b-ok">نشط</span>` : `<span class="badge b-muted">معطل</span>`}</td><td><button class="btn sm" data-edit="${u.id}">تعديل</button></td></tr>`).join("")}</tbody></table>
      <p class="muted">الصلاحيات: <strong>مدير النظام</strong> كل شيء. <strong>المحاسب</strong> الفواتير والمشتريات والقيود والتقارير. <strong>الكاشير</strong> نقطة البيع والفواتير المبسطة التي أصدرها فقط.</p></div>`;
  }
  const form = (u = {}) => {
    modal(`<h2>${u.id ? "تعديل مستخدم" : "مستخدم جديد"}</h2><div id="mErr"></div><form id="usrForm" class="grid g2">
      ${field("email", "البريد الإلكتروني", u.email, 'type="email" required dir="ltr" autocomplete="off"')}${field("full_name", "الاسم الكامل", u.full_name)}
      <div><label>الدور</label><select name="role">${Object.entries(META.roles).map(([k, v]) => `<option value="${k}" ${u.role === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      <div><label>وحدة الفوترة الافتراضية</label><select name="egs_unit_id"><option value="">—</option>${units.map((x) => `<option value="${x.id}" ${u.egs_unit_id === x.id ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></div>
      ${field("password", u.id ? "كلمة مرور جديدة (اتركها فارغة لعدم التغيير)" : "كلمة المرور (8 أحرف على الأقل)", "", `type="password" autocomplete="new-password" ${u.id ? "" : "required"}`)}
      <div><label><input type="checkbox" name="active" ${u.active === false ? "" : "checked"} style="width:auto"> الحساب نشط</label></div>
      <div class="row-actions" style="grid-column:1/-1"><button class="btn primary">حفظ</button><button type="button" class="btn" onclick="closeModal()">إلغاء</button></div></form>`);
    $("#usrForm").onsubmit = async (e) => {
      e.preventDefault();
      const d = formData(e.target);
      const body = { ...d, egs_unit_id: d.egs_unit_id ? Number(d.egs_unit_id) : null, password: d.password || null };
      try { await api(`/api/users${u.id ? "/" + u.id : ""}`, { method: u.id ? "PUT" : "POST", body }); closeModal(); toast("تم الحفظ"); pageUsers(); }
      catch (err) { $("#mErr").innerHTML = errBox(err.errors); }
    };
  };
  $("#addUser").onclick = () => form();
  app.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => form(users.find((u) => u.id == b.dataset.edit)));
}

function changePassword() {
  modal(`<h2>تغيير كلمة المرور</h2><div id="mErr"></div><form id="pwForm" class="grid">
    ${field("current_password", "كلمة المرور الحالية", "", 'type="password" required autocomplete="current-password"')}
    ${field("new_password", "كلمة المرور الجديدة", "", 'type="password" required autocomplete="new-password"')}
    <div class="row-actions"><button class="btn primary">حفظ</button><button type="button" class="btn" onclick="closeModal()">إلغاء</button></div></form>`);
  $("#pwForm").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/auth/change-password", { method: "POST", body: formData(e.target) }); closeModal(); toast("تم تغيير كلمة المرور"); }
    catch (err) { $("#mErr").innerHTML = errBox(err.errors); }
  };
}

// ------------------------------------------------------------ الدخول
function authCard(title, sub, fields, btn) {
  const a = $("#authScreen");
  a.innerHTML = `<div class="card"><div class="logo">ح</div><h1 style="margin-bottom:4px">${title}</h1><p class="muted" style="margin-top:0">${sub}</p>
    <div id="aErr"></div><form id="authForm" class="grid">${fields}<button class="btn primary" style="justify-content:center">${btn}</button></form></div>`;
  a.classList.remove("hidden");
  return $("#authForm");
}
function showLogin() {
  ME = null;
  const f = authCard("تسجيل الدخول", "حساب — المحاسبة والفوترة الإلكترونية",
    `${field("email", "البريد الإلكتروني", "", 'type="email" required autocomplete="email" dir="ltr" autofocus')}${field("password", "كلمة المرور", "", 'type="password" required autocomplete="current-password"')}`, "دخول");
  f.onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/auth/login", { method: "POST", body: formData(f) }); $("#authScreen").classList.add("hidden"); history.replaceState(null, "", "/"); await start(); }
    catch (err) { $("#aErr").innerHTML = errBox(err.errors, "تعذر تسجيل الدخول:"); }
  };
}
function showSetup() {
  const f = authCard("مرحبًا بك في حساب", "أنشئ حساب مدير النظام للبدء",
    `${field("full_name", "الاسم الكامل")}${field("email", "البريد الإلكتروني", "", 'type="email" required dir="ltr" autocomplete="email"')}
     ${field("password", "كلمة المرور (8 أحرف على الأقل)", "", 'type="password" required minlength="8" autocomplete="new-password"')}`, "إنشاء الحساب");
  f.onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/auth/setup", { method: "POST", body: formData(f) }); $("#authScreen").classList.add("hidden"); location.hash = "#/zatca"; await start(); }
    catch (err) { $("#aErr").innerHTML = errBox(err.errors, "تعذر إنشاء الحساب:"); }
  };
}

// ------------------------------------------------------------ التوجيه
async function loadUser() {
  ME = await api("/api/auth/me");
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("hidden", !can(a.dataset.perm)));
  const units = await api("/api/units");
  const active = units.filter((u) => u.onboarding_status === "active");
  $("#envBadge").innerHTML = active.length
    ? `<div>متصل بالهيئة</div><div style="color:#93a79d">${active.length} من ${units.length} وحدة — ${esc(active[0].environment_label)}</div>`
    : `<div>غير مربوط بالهيئة</div>`;
  $("#userBox").innerHTML = `<div>${esc(ME.full_name || ME.email)}<small>${esc(ME.role_name)}</small></div>
    <div><button id="pwBtn" title="تغيير كلمة المرور">كلمة المرور</button> <button id="logoutBtn">خروج</button></div>`;
  $("#logoutBtn").onclick = async () => { await api("/api/auth/logout", { method: "POST" }); showLogin(); };
  $("#pwBtn").onclick = changePassword;
}
const routes = { dashboard: pageDashboard, pos: pagePos, invoices: pageInvoices, "new-invoice": pageNewInvoice, invoice: pageInvoice,
  quotations: pageQuotations, "quotation-form": pageQuotationForm, quotation: pageQuotation, vouchers: () => pageVouchers(), voucher: pageVoucher,
  statement: pageStatement, suppliers: pageSuppliers,
  ledger: () => { const [path, qs] = location.hash.split("?"); const p = new URLSearchParams(qs || "");
    return pageReports("ledger", { account: path.split("/")[2], from: p.get("from") || "", to: p.get("to") || "" }); },
  receipt: pageReceipt, customers: pageCustomers, products: pageProducts, purchases: pagePurchases, journal: pageJournal,
  accounts: pageAccounts, reports: () => pageReports(), zatca: pageZatca, users: () => pageUsers() };
async function router() {
  if (!ME) return;
  const home = ME.role === "cashier" ? "pos" : "dashboard";
  let [, page = home, arg] = location.hash.split("/");
  const navLink = document.querySelector(`#nav a[data-page="${page}"]`);
  if (!routes[page] || (navLink && !can(navLink.dataset.perm))) { page = home; arg = undefined; history.replaceState(null, "", "#/" + home); }
  document.body.classList.remove("receipt-mode");
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === page || (page === "invoice" && a.dataset.page === "invoices")));
  app.innerHTML = `<p class="muted">جارٍ التحميل…</p>`;
  try { await (routes[page] || pageDashboard)(arg); } catch (e) { app.innerHTML = errBox(e.errors || [String(e)]); }
}
async function start() {
  try { await loadUser(); } catch { return; }
  router();
}
(async () => {
  META = await api("/api/meta");
  window.addEventListener("hashchange", router);
  const st = await api("/api/auth/status");
  if (st.needs_setup) return showSetup();
  try { await loadUser(); } catch { return showLogin(); }
  router();
})();

// حساب - واجهة المستخدم
const $ = (s, r = document) => r.querySelector(s);
const app = $("#app");
let META = null;

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (v) => Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const today = () => new Date().toISOString().slice(0, 10);

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  const data = res.headers.get("content-type")?.includes("json") ? await res.json() : await res.text();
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
const errBox = (errs) => `<div class="alert bad"><strong>تعذر الحفظ:</strong><ul>${errs.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></div>`;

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
  const d = await api("/api/dashboard");
  const sc = d.invoice_status_counts;
  app.innerHTML = `
    <h1>لوحة التحكم</h1>
    ${!d.company_ready ? `<div class="alert warn">أكمل بيانات المنشأة أولًا من صفحة <a href="#/zatca">الربط مع الهيئة</a>.</div>` : ""}
    ${d.onboarding_status !== "active" ? `<div class="alert info">المنشأة غير مربوطة بالهيئة بعد. الفواتير ستوقَّع محليًا ولن تُرسل. <a href="#/zatca">ابدأ الربط</a></div>` : ""}
    <div class="grid g4">
      <div class="card stat"><div class="label">إيرادات الشهر</div><div class="value">${money(d.month_revenue)}</div></div>
      <div class="card stat"><div class="label">مصروفات الشهر</div><div class="value">${money(d.month_expenses)}</div></div>
      <div class="card stat"><div class="label">صافي الربح</div><div class="value">${money(d.month_net)}</div></div>
      <div class="card stat"><div class="label">عدد الفواتير</div><div class="value">${d.invoices_count}</div></div>
    </div>
    <div class="card"><h2>حالة الفواتير لدى الهيئة</h2>
      <div class="row-actions">${Object.keys(sc).length ? Object.entries(sc).map(([s, n]) => `${badge(s)} <strong>${n}</strong>`).join(" &nbsp; ") : `<span class="muted">لا توجد فواتير بعد</span>`}</div>
      ${d.pending ? `<p class="alert warn" style="margin-top:12px">لديك ${d.pending} فاتورة لم تُرسل بنجاح. الفواتير المبسطة يجب الإبلاغ عنها خلال 24 ساعة.</p>` : ""}
    </div>
    <a class="btn primary" href="#/new-invoice">+ فاتورة جديدة</a>`;
}

// ------------------------------------------------------------ الفواتير
async function pageInvoices() {
  const list = await api("/api/invoices");
  app.innerHTML = `
    <div class="toolbar"><h1>الفواتير</h1><a class="btn primary" href="#/new-invoice">+ فاتورة جديدة</a></div>
    <div class="card table-wrap"><table>
      <thead><tr><th>الرقم</th><th>النوع</th><th>العميل</th><th>التاريخ</th><th class="num">الإجمالي</th><th>الحالة</th><th></th></tr></thead>
      <tbody>${list.map((i) => `<tr>
        <td><a href="#/invoice/${i.id}">${esc(i.number)}</a></td>
        <td>${DOC[i.doc_type]} ${SUB[i.subtype]}</td><td>${esc(i.customer_name)}</td><td>${i.issue_date}</td>
        <td class="num">${money(i.total)}</td><td>${badge(i.status)}</td>
        <td class="row-actions">
          <a class="btn sm" href="#/invoice/${i.id}">عرض</a>
          ${["signed", "error"].includes(i.status) ? `<button class="btn sm" data-submit="${i.id}">إرسال للهيئة</button>` : ""}
        </td></tr>`).join("") || `<tr><td colspan="7" class="muted">لا توجد فواتير</td></tr>`}</tbody>
    </table></div>`;
  app.querySelectorAll("[data-submit]").forEach((b) => b.onclick = async () => {
    b.disabled = true;
    try { const r = await api(`/api/invoices/${b.dataset.submit}/submit`, { method: "POST" }); toast(STATUS[r.status]?.[0] || r.status); }
    catch (e) { toast(e.errors.join("، ")); }
    pageInvoices();
  });
}

async function pageNewInvoice() {
  const [customers, products] = await Promise.all([api("/api/customers"), api("/api/products")]);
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
        <div><label><input type="checkbox" name="paid" checked style="width:auto"> مدفوعة (غير آجلة)</label></div>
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
  const prodOpts = `<option value="">— بند يدوي —</option>` + products.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("");
  const addLine = () => {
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
    $("#lines").appendChild(tr);
    $(".l-prod", tr).onchange = (e) => {
      const p = products.find((x) => x.id == e.target.value);
      if (p) { $(".l-name", tr).value = p.name; $(".l-price", tr).value = p.unit_price; $(".l-cat", tr).value = p.tax_category; $(".l-ex", tr).value = p.exemption_code || ""; }
      recalc();
    };
    $(".l-del", tr).onclick = () => { tr.remove(); recalc(); };
    tr.querySelectorAll("input,select").forEach((el) => el.addEventListener("input", recalc));
    recalc();
  };
  const readLines = () => [...$("#lines").children].map((tr) => ({
    product_id: $(".l-prod", tr).value ? Number($(".l-prod", tr).value) : null,
    name: $(".l-name", tr).value, quantity: Number($(".l-qty", tr).value), unit_price: Number($(".l-price", tr).value),
    discount: Number($(".l-disc", tr).value || 0), tax_category: $(".l-cat", tr).value,
    tax_percent: $(".l-cat", tr).value === "S" ? 15 : 0, exemption_code: $(".l-ex", tr).value, _tr: tr,
  }));
  const r2 = (n) => Math.round((n + Number.EPSILON) * 100) / 100;
  function recalc() {
    let sub = 0, vat = 0;
    for (const l of readLines()) {
      $(".l-ex", l._tr).classList.toggle("hidden", l.tax_category === "S");
      const net = r2(l.quantity * l.unit_price - l.discount), v = r2(net * l.tax_percent / 100);
      $(".l-total", l._tr).textContent = money(net + v);
      sub += net; vat += v;
    }
    $("#totals").innerHTML = `<div><span>الإجمالي قبل الضريبة</span><span>${money(sub)}</span></div>
      <div><span>ضريبة القيمة المضافة</span><span>${money(vat)}</span></div>
      <div class="grand"><span>الإجمالي</span><span>${money(sub + vat)} ر.س</span></div>`;
  }
  form.doc_type.onchange = () => document.querySelectorAll(".note-only").forEach((e) => e.classList.toggle("hidden", form.doc_type.value === "invoice"));
  $("#addLine").onclick = addLine;
  addLine();
  form.onsubmit = async (e) => {
    e.preventDefault();
    const d = formData(form);
    const body = { ...d, customer_id: d.customer_id ? Number(d.customer_id) : null,
      lines: readLines().map(({ _tr, ...l }) => l) };
    $("#saveBtn").disabled = true;
    try {
      const inv = await api("/api/invoices", { method: "POST", body });
      toast(`تم إصدار ${inv.number}: ${STATUS[inv.status]?.[0]}`);
      location.hash = `#/invoice/${inv.id}`;
    } catch (err) { $("#errs").innerHTML = errBox(err.errors); window.scrollTo(0, 0); $("#saveBtn").disabled = false; }
  };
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
        <button class="btn" onclick="print()">طباعة</button>
        <a class="btn" href="/api/invoices/${inv.id}/xml">تنزيل XML</a>
        <a class="btn" href="#/invoices">رجوع</a>
      </div>
    </div>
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
  const sb = $("#sendBtn");
  if (sb) sb.onclick = async () => {
    sb.disabled = true;
    try { await api(`/api/invoices/${id}/submit`, { method: "POST" }); } catch (e) { toast(e.errors.join("، ")); }
    pageInvoice(id);
  };
}

// ------------------------------------------------------------ العملاء والمنتجات
function crudPage({ title, path, columns, formHtml, toBody }) {
  return async function render() {
    const list = await api(`/api/${path}`);
    app.innerHTML = `
      <div class="toolbar"><h1>${title}</h1><button class="btn primary" id="addBtn">+ إضافة</button></div>
      <div class="card table-wrap"><table>
        <thead><tr>${columns.map((c) => `<th class="${c.num ? "num" : ""}">${c.label}</th>`).join("")}<th></th></tr></thead>
        <tbody>${list.map((o) => `<tr>${columns.map((c) => `<td class="${c.num ? "num" : ""}">${c.render ? c.render(o) : esc(o[c.key])}</td>`).join("")}
          <td class="row-actions"><button class="btn sm" data-edit="${o.id}">تعديل</button><button class="btn sm danger" data-del="${o.id}">حذف</button></td></tr>`).join("")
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
    $("#addBtn").onclick = () => open();
    app.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => open(list.find((o) => o.id == b.dataset.edit)));
    app.querySelectorAll("[data-del]").forEach((b) => b.onclick = async () => {
      if (!confirm("تأكيد الحذف؟")) return;
      try { await api(`/api/${path}/${b.dataset.del}`, { method: "DELETE" }); render(); } catch (e) { toast(e.errors.join("، ")); }
    });
  };
}

const pageCustomers = crudPage({
  title: "العملاء", path: "customers",
  columns: [{ key: "name", label: "الاسم" }, { key: "vat_number", label: "الرقم الضريبي" }, { key: "city", label: "المدينة" }, { key: "phone", label: "الجوال" }],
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
  title: "المنتجات والخدمات", path: "products",
  columns: [{ key: "name", label: "الاسم" }, { key: "sku", label: "الرمز" }, { label: "السعر", num: true, render: (o) => money(o.unit_price) },
    { label: "الضريبة", render: (o) => o.tax_category === "S" ? `${o.tax_percent}%` : esc(META.tax_categories[o.tax_category]) },
    { label: "المخزون", num: true, render: (o) => o.track_stock ? o.stock_qty : "—" }],
  formHtml: (o) => `<div class="grid g2">
    ${field("name", "الاسم *", o.name, "required")}${field("sku", "الرمز", o.sku)}
    ${field("unit_price", "سعر البيع (قبل الضريبة)", o.unit_price ?? 0, 'type="number" step="0.01" min="0"')}
    ${field("cost", "التكلفة", o.cost ?? 0, 'type="number" step="0.01" min="0"')}
    <div><label>فئة الضريبة</label><select name="tax_category">${Object.entries(META.tax_categories).map(([k, v]) => `<option value="${k}" ${o.tax_category === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
    <div><label>سبب الإعفاء (لغير الخاضع)</label><select name="exemption_code"><option value="">—</option>${Object.entries(META.exemption_reasons).map(([k, v]) => `<option value="${k}" ${o.exemption_code === k ? "selected" : ""}>${k} - ${esc(v)}</option>`).join("")}</select></div>
    <div><label>الوحدة</label><select name="unit_code">${[["PCE", "قطعة"], ["KGM", "كيلوغرام"], ["LTR", "لتر"], ["MTR", "متر"], ["HUR", "ساعة"], ["DAY", "يوم"], ["E48", "خدمة"]].map(([k, v]) => `<option value="${k}" ${o.unit_code === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
    <div><label><input type="checkbox" name="track_stock" ${o.track_stock ? "checked" : ""} style="width:auto"> تتبع المخزون</label>
      <input name="stock_qty" type="number" step="0.001" value="${o.stock_qty ?? 0}"></div></div>`,
  toBody: (d) => ({ ...d, tax_percent: d.tax_category === "S" ? 15 : 0 }),
});

// ------------------------------------------------------------ المشتريات
async function pagePurchases() {
  const [list, accounts] = await Promise.all([api("/api/purchases"), api("/api/accounts")]);
  const expAcc = accounts.filter((a) => a.type === "expense" || a.type === "asset");
  app.innerHTML = `
    <div class="toolbar"><h1>المشتريات والمصروفات</h1></div>
    <div class="card"><h2>تسجيل فاتورة مشتريات / مصروف</h2><div id="pErr"></div>
      <form id="pForm" class="grid g4">
        ${field("date", "التاريخ", today(), 'type="date" required')}${field("supplier_name", "المورد *", "", "required")}
        ${field("supplier_vat", "الرقم الضريبي للمورد", "", 'maxlength="15"')}${field("reference", "رقم فاتورة المورد")}
        <div><label>الحساب</label><select name="account_id">${expAcc.map((a) => `<option value="${a.id}" ${a.code === "5206" ? "selected" : ""}>${a.code} ${esc(a.name)}</option>`).join("")}</select></div>
        ${field("net", "المبلغ قبل الضريبة", "0", 'type="number" step="0.01" min="0" id="pNet"')}
        ${field("vat", "ضريبة المدخلات", "0", 'type="number" step="0.01" min="0" id="pVat"')}
        <div><label><input type="checkbox" name="paid" checked style="width:auto"> مدفوعة نقدًا</label></div>
        <div style="grid-column: 1 / -1">${field("description", "البيان")}</div>
        <div><button class="btn primary">حفظ</button></div>
      </form></div>
    <div class="card table-wrap"><table>
      <thead><tr><th>التاريخ</th><th>المورد</th><th>المرجع</th><th>الحساب</th><th class="num">الصافي</th><th class="num">الضريبة</th><th class="num">الإجمالي</th></tr></thead>
      <tbody>${list.map((p) => `<tr><td>${p.date}</td><td>${esc(p.supplier_name)}</td><td>${esc(p.reference)}</td><td>${esc(p.account_name)}</td>
        <td class="num">${money(p.net)}</td><td class="num">${money(p.vat)}</td><td class="num">${money(p.total)}</td></tr>`).join("") || `<tr><td colspan="7" class="muted">لا توجد مشتريات</td></tr>`}</tbody>
    </table></div>`;
  $("#pNet").oninput = () => { $("#pVat").value = (Math.round(Number($("#pNet").value) * 15) / 100).toFixed(2); };
  $("#pForm").onsubmit = async (e) => {
    e.preventDefault();
    const d = formData(e.target);
    try { await api("/api/purchases", { method: "POST", body: { ...d, account_id: Number(d.account_id) } }); toast("تم الحفظ وترحيل القيد"); pagePurchases(); }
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
    <div class="card table-wrap"><table><thead><tr><th>الرمز</th><th>الحساب</th><th>النوع</th></tr></thead>
      <tbody>${list.map((a) => `<tr><td>${esc(a.code)}</td><td>${esc(a.name)}</td><td>${ACC_TYPES[a.type]}</td></tr>`).join("")}</tbody></table></div>`;
  $("#aForm").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/accounts", { method: "POST", body: formData(e.target) }); pageAccounts(); }
    catch (err) { $("#aErr").innerHTML = errBox(err.errors); }
  };
}

// ------------------------------------------------------------ التقارير
async function pageReports(tab = "vat") {
  const y = new Date().getFullYear(), m = new Date().getMonth();
  const qStart = new Date(y, Math.floor(m / 3) * 3, 1);
  const defFrom = `${qStart.getFullYear()}-${String(qStart.getMonth() + 1).padStart(2, "0")}-01`;
  app.innerHTML = `
    <h1>التقارير</h1>
    <div class="tabs no-print">${[["vat", "إقرار ضريبة القيمة المضافة"], ["tb", "ميزان المراجعة"], ["is", "قائمة الدخل"], ["bs", "الميزانية العمومية"]]
      .map(([k, v]) => `<button data-tab="${k}" class="${k === tab ? "active" : ""}">${v}</button>`).join("")}</div>
    <div class="card no-print grid g4">${field("from", "من", defFrom, 'type="date" id="rFrom"')}${field("to", "إلى", today(), 'type="date" id="rTo"')}
      <div style="align-self:end" class="row-actions"><button class="btn primary" id="rRun">عرض</button><button class="btn" onclick="print()">طباعة</button></div></div>
    <div id="report"></div>`;
  app.querySelectorAll("[data-tab]").forEach((b) => b.onclick = () => pageReports(b.dataset.tab));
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
    } else if (tab === "tb") {
      const r = await api(`/api/reports/trial-balance?date_from=${f}&date_to=${t}`);
      out.innerHTML = `<div class="card table-wrap"><h2>ميزان المراجعة</h2><table><thead><tr><th>الرمز</th><th>الحساب</th><th class="num">مدين</th><th class="num">دائن</th><th class="num">رصيد مدين</th><th class="num">رصيد دائن</th></tr></thead>
        <tbody>${r.rows.map((x) => `<tr><td>${x.code}</td><td>${esc(x.name)}</td><td class="num">${money(x.debit)}</td><td class="num">${money(x.credit)}</td><td class="num">${money(x.balance_debit)}</td><td class="num">${money(x.balance_credit)}</td></tr>`).join("")}</tbody>
        <tfoot><tr><td></td><td>الإجمالي</td><td class="num">${money(r.total_debit)}</td><td class="num">${money(r.total_credit)}</td><td></td><td></td></tr></tfoot></table></div>`;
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

// ------------------------------------------------------------ الربط مع الهيئة
async function pageZatca() {
  const c = await api("/api/company");
  const ST = { not_started: ["لم يبدأ", "b-muted"], failed: ["فشل", "b-bad"], active: ["مربوط ونشط", "b-ok"] };
  const [stT, stC] = ST[c.onboarding_status] || [c.onboarding_status, "b-muted"];
  app.innerHTML = `
    <h1>الربط مع هيئة الزكاة والضريبة والجمارك</h1>
    <div class="card"><h2>1. بيانات المنشأة</h2><div id="cErr"></div>
      ${c.validation_errors.length ? `<div class="alert warn"><ul>${c.validation_errors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></div>` : ""}
      <form id="cForm" class="grid g3">
        ${field("name", "اسم المنشأة (كما في السجل)", c.name)}${field("vat_number", "الرقم الضريبي (15 رقمًا)", c.vat_number, 'maxlength="15"')}
        ${field("crn", "رقم السجل التجاري", c.crn)}${field("street", "الشارع", c.street)}
        ${field("building_number", "رقم المبنى (4 أرقام)", c.building_number, 'maxlength="4"')}${field("additional_number", "الرقم الإضافي", c.additional_number, 'maxlength="4"')}
        ${field("district", "الحي", c.district)}${field("city", "المدينة", c.city)}${field("postal_code", "الرمز البريدي (5 أرقام)", c.postal_code, 'maxlength="5"')}
        ${field("branch_name", "اسم الفرع", c.branch_name)}${field("industry", "النشاط", c.industry)}${field("invoice_prefix", "بادئة رقم الفاتورة", c.invoice_prefix)}
        <div><button class="btn primary">حفظ البيانات</button></div>
      </form></div>
    <div class="card"><h2>2. تسجيل وحدة الفوترة لدى الهيئة (Onboarding) ${`<span class="badge ${stC}">${stT}</span>`}</h2>
      <p class="muted">يُنشئ البرنامج مفتاحًا خاصًا وطلب شهادة، ثم يحصل على شهادة الامتثال، ويجتاز فحوصات الامتثال الستة تلقائيًا، ثم يحصل على شهادة الإنتاج.</p>
      ${c.onboarding_status === "active" ? `<div class="alert ok">المنشأة مربوطة على ${esc(META.environments[c.environment])}. الفواتير الجديدة تُرسل تلقائيًا للهيئة.</div>` : ""}
      <div class="grid g3">
        <div><label>البيئة</label><select id="env">${Object.entries(META.environments).map(([k, v]) => `<option value="${k}" ${c.environment === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
        <div><label>رمز OTP</label><input id="otp" placeholder="من بوابة فاتورة" inputmode="numeric"></div>
        <div style="align-self:end"><button class="btn primary" id="onbBtn" ${c.validation_errors.length ? "disabled" : ""}>بدء الربط</button></div>
      </div>
      <div class="alert info" style="margin-top:14px" id="envHint"></div>
      <div id="onbLog">${renderLog(c.onboarding_log)}</div>
    </div>`;
  const hint = () => {
    const e = $("#env").value;
    $("#envHint").innerHTML = e === "sandbox"
      ? "بيئة المطورين للتجربة فقط: رمز OTP ثابت (123345) ويُملأ تلقائيًا. الفواتير لا تُحسب رسميًا."
      : `للحصول على رمز OTP: ادخل إلى <strong>بوابة فاتورة</strong> (fatoora.zatca.gov.sa) ← «تسجيل جهاز جديد» ← أنشئ الرمز (صالح لمدة ساعة).
         ${e === "production" ? "<br><strong>تنبيه:</strong> بيئة الإنتاج تُصدر فواتير ذات أثر قانوني." : ""}`;
  };
  $("#env").onchange = hint; hint();
  $("#cForm").onsubmit = async (e) => {
    e.preventDefault();
    try { await api("/api/company", { method: "PUT", body: formData(e.target) }); toast("تم حفظ بيانات المنشأة"); pageZatca(); }
    catch (err) { $("#cErr").innerHTML = errBox(err.errors); }
  };
  $("#onbBtn").onclick = async () => {
    const env = $("#env").value;
    if (env === "production" && !confirm("سيتم الربط مع بيئة الإنتاج الرسمية. هل أنت متأكد؟")) return;
    $("#onbBtn").disabled = true; $("#onbLog").innerHTML = `<p class="muted">جارٍ التواصل مع الهيئة… قد يستغرق ذلك دقيقة.</p>`;
    try { const r = await api("/api/onboarding", { method: "POST", body: { environment: env, otp: $("#otp").value || null } });
      toast(r.status === "active" ? "تم الربط بنجاح" : "فشل الربط"); pageZatca(); loadEnv(); }
    catch (err) { $("#onbLog").innerHTML = errBox(err.errors); $("#onbBtn").disabled = false; }
  };
}
function renderLog(log) {
  if (!log?.length) return "";
  return `<h3>سجل آخر عملية ربط</h3><ul class="steps">${log.map((s) => `<li class="${s.ok ? "ok" : "fail"}">${esc(s.step)}
    ${s.detail ? `<pre class="json">${esc(typeof s.detail === "string" ? s.detail : JSON.stringify(s.detail, null, 2))}</pre>` : ""}</li>`).join("")}</ul>`;
}

// ------------------------------------------------------------ التوجيه
async function loadEnv() {
  const c = await api("/api/company");
  $("#envBadge").innerHTML = `<div>${esc(c.name || "منشأة غير مسماة")}</div><div style="color:#93a79d">${c.onboarding_status === "active" ? "متصل: " + esc(META.environments[c.environment]) : "غير مربوط بالهيئة"}</div>`;
}
const routes = { dashboard: pageDashboard, invoices: pageInvoices, "new-invoice": pageNewInvoice, invoice: pageInvoice,
  customers: pageCustomers, products: pageProducts, purchases: pagePurchases, journal: pageJournal, accounts: pageAccounts,
  reports: () => pageReports(), zatca: pageZatca };
async function router() {
  const [, page = "dashboard", arg] = location.hash.split("/");
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === page || (page === "invoice" && a.dataset.page === "invoices")));
  app.innerHTML = `<p class="muted">جارٍ التحميل…</p>`;
  try { await (routes[page] || pageDashboard)(arg); } catch (e) { app.innerHTML = errBox(e.errors || [String(e)]); }
}
(async () => {
  META = await api("/api/meta");
  window.addEventListener("hashchange", router);
  await loadEnv();
  router();
})();

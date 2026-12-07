const byId = (id) => document.getElementById(id);
const labels = {
  "": "Total uploads", AUTO_PROCESSED: "Auto-processed", NEEDS_HUMAN_REVIEW: "Needs review",
  REVIEW_RESOLVED: "Reviewed", REJECTED: "Rejected",
};
const fieldLabels = {
  vendor_name: "Vendor name", invoice_date: "Invoice date", total_amount: "Total amount (INR)", tax_amount: "Tax amount (INR)",
};
const flaggedField = {
  vendor_name: ["VENDOR_MISSING"], invoice_date: ["DATE_MISSING", "DATE_IN_FUTURE"],
  total_amount: ["TOTAL_MISSING"], tax_amount: ["TAX_MISSING"],
};
const cash = new Intl.NumberFormat("en-IN", {minimumFractionDigits: 2, maximumFractionDigits: 2});
let snapshot = {total: 0, counts: {}, invoices: []};
let selected = null;
let uploading = false;

function node(tag, value, className) {
  const element = document.createElement(tag);
  if (value !== undefined) element.textContent = value;
  if (className) element.className = className;
  return element;
}

function notice(message, error = false) {
  const item = byId("message");
  item.textContent = message;
  item.dataset.error = error;
  item.hidden = !message;
}

async function api(url, options) {
  const response = await fetch(url, options);
  const content = await response.json();
  if (!response.ok && content.status !== "REJECTED") {
    const details = Array.isArray(content.detail)
      ? content.detail.map((entry) => typeof entry === "string" ? entry : entry.msg).join(" ")
      : content.detail;
    throw new Error(details || "The request could not be completed.");
  }
  return content;
}

function pill(status) {
  const item = node("span", labels[status], "pill");
  item.dataset.status = status;
  return item;
}

function render() {
  const current = byId("filter").value;
  byId("metrics").replaceChildren(...Object.entries(labels).map(([status, label]) => {
    const button = node("button", undefined, "metric");
    button.type = "button";
    button.dataset.status = status;
    button.setAttribute("aria-pressed", current === status);
    button.append(node("strong", status ? snapshot.counts[status] ?? 0 : snapshot.total), node("span", label));
    button.addEventListener("click", () => {
      byId("filter").value = status;
      render();
      byId("metrics").querySelector(`[data-status="${status}"]`).focus();
    });
    return button;
  }));
  const visible = snapshot.invoices.filter((row) => !current || row.status === current);
  byId("rows").replaceChildren(...visible.map((row) => {
    const tr = node("tr");
    const vendor = node("td");
    vendor.append(node("strong", row.vendor_name || row.filename));
    if (row.vendor_name) vendor.append(node("small", row.filename));
    const status = node("td");
    status.append(pill(row.status));
    const action = node("td");
    const open = node("button", "Open", "text-button");
    open.type = "button";
    open.setAttribute("aria-label", `Open invoice ${row.id}: ${row.vendor_name || row.filename}`);
    open.addEventListener("click", () => detail(row));
    action.append(open);
    tr.append(vendor, node("td", row.invoice_date || "—"),
      node("td", row.total_amount === null ? "—" : cash.format(row.total_amount)), status, action);
    return tr;
  }));
  byId("empty").hidden = visible.length !== 0;
}

async function refresh() {
  snapshot = await api("/api/invoices");
  render();
}

function select(file) {
  selected = file || null;
  byId("file-label").textContent = selected?.name || "Choose or drop an invoice";
  byId("upload-button").disabled = !selected || uploading;
}

function samplesVisible(visible) {
  byId("sample-list").hidden = !visible;
  byId("samples-button").setAttribute("aria-expanded", visible);
}

async function loadSamples() {
  const samples = await api("/samples/expected.json");
  byId("sample-list").replaceChildren(...samples.map((item) => {
    const button = node("button", item.case, "text-button");
    button.type = "button";
    button.addEventListener("click", async () => {
      samplesVisible(false);
      try {
        const response = await fetch(`/samples/${encodeURIComponent(item.file)}`);
        if (!response.ok) throw new Error("Mock invoice could not be loaded.");
        select(new File([await response.blob()], item.file));
        byId("upload-button").focus();
      } catch (error) { notice(error.message, true); }
    });
    return button;
  }));
}

function detail(row) {
  const dialog = byId("detail");
  byId("detail-id").textContent = `Upload #${row.id} · ${row.filename}`;
  byId("detail-title").textContent = row.vendor_name || "Invoice details";
  const content = byId("detail-content");
  content.replaceChildren();
  const previewBox = node("div");
  const panel = node("div", undefined, "review-panel");
  panel.append(pill(row.status));
  if (row.status === "REJECTED") {
    panel.append(node("p", row.rejection_reason));
  } else {
    const original = node("a", "Open complete original ↗", "original-link");
    original.href = `/api/invoices/${row.id}/document`;
    original.target = "_blank";
    original.rel = "noopener";
    const preview = node("img", undefined, "preview");
    preview.src = `/api/invoices/${row.id}/preview`;
    preview.alt = "First-page preview of the original invoice";
    previewBox.append(original, preview);
    const open = row.status === "NEEDS_HUMAN_REVIEW";
    panel.append(node("p", open ? "Compare the fields with the original. Use a verified corrected copy when the source is wrong." :
      row.status === "REVIEW_RESOLVED" ? `Reviewed by ${row.reviewer}. ${row.review_note}` : "The invoice passed intake validation."));
    if (row.reasons.length) {
      const reasons = node("ul", undefined, "reasons");
      row.reasons.forEach((reason) => reasons.append(node("li", open ? reason : `At intake · ${reason}`)));
      panel.append(reasons);
    }
    const form = node("form");
    const fields = node("div", undefined, "fields");
    Object.entries(fieldLabels).forEach(([key, label]) => {
      const wrap = node("label", label);
      const input = node("input");
      input.name = key;
      input.value = row[key] ?? "";
      input.readOnly = !open;
      input.required = open;
      input.dataset.flag = open && flaggedField[key].some((code) => row.reason_codes.includes(code));
      if (key === "invoice_date") input.type = "date";
      if (key.endsWith("_amount")) { input.inputMode = "decimal"; input.pattern = "[0-9]+(\\.[0-9]{1,2})?"; }
      if (key === "vendor_name") input.maxLength = 180;
      wrap.append(input);
      fields.append(wrap);
    });
    form.append(fields);
    if (open) {
      const reviewer = node("label", "Reviewer name");
      const name = node("input");
      name.name = "reviewer";
      name.required = true;
      name.maxLength = 80;
      reviewer.append(name);
      const note = node("label", "What did you verify or correct?");
      const text = node("textarea");
      text.name = "note";
      text.rows = 2;
      text.required = true;
      text.maxLength = 500;
      note.append(text);
      const submit = node("button", "Save review", "primary");
      const error = node("p", undefined, "form-error");
      error.setAttribute("role", "alert");
      error.hidden = true;
      form.append(reviewer, note, submit, error);
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        submit.disabled = true;
        error.hidden = true;
        try {
          const resolved = await api(`/api/invoices/${row.id}/resolve`, {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify(Object.fromEntries(new FormData(form))),
          });
          detail(resolved);
          byId("close-detail").focus();
          await refresh();
          notice(`Review saved for upload #${row.id}.`);
        } catch (failure) {
          error.textContent = failure.message;
          error.hidden = false;
        } finally { submit.disabled = false; }
      });
    }
    panel.append(form);
    const audit = node("details");
    audit.append(node("summary", "Original extraction and SQL audit"), node("pre", JSON.stringify({
      upload_id: row.id, model: row.model, extraction_ms: row.latency_ms, intake_status: row.intake_status,
      reasons: row.reason_codes, extracted: row.original_fields, resolved_at: row.resolved_at,
    }, null, 2)));
    panel.append(audit);
  }
  content.append(previewBox, panel);
  if (!dialog.open) dialog.showModal();
}

byId("file").addEventListener("change", (event) => select(event.target.files[0]));
byId("filter").addEventListener("change", render);
byId("close-detail").addEventListener("click", () => byId("detail").close());
byId("samples-button").addEventListener("click", () => samplesVisible(byId("sample-list").hidden));
const drop = byId("drop");
drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("drag"); });
drop.addEventListener("dragleave", () => drop.classList.remove("drag"));
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  drop.classList.remove("drag");
  if (!uploading) select(event.dataTransfer.files[0]);
});
byId("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selected || uploading) return;
  const data = new FormData();
  data.append("file", selected);
  uploading = true;
  const button = byId("upload-button");
  button.disabled = true;
  button.textContent = "Extracting…";
  notice("");
  try {
    const row = await api("/api/invoices", {method: "POST", body: data});
    byId("filter").value = "";
    await refresh();
    notice(row.rejection_reason || `Upload #${row.id} · ${labels[row.status]}.`, row.status === "REJECTED");
    select(null);
    byId("file").value = "";
    detail(row);
  } catch (error) { notice(error.message, true); }
  finally {
    uploading = false;
    button.disabled = !selected;
    button.textContent = "Extract fields ↗";
  }
});

Promise.all([refresh(), loadSamples(), api("/api/config").then((config) => {
  byId("mode").textContent = config.ready ? ({vision: "Live · NVIDIA Vision", parse: "Live · NVIDIA Parse", fixture: "Fixture replay"})[config.mode] : "API key missing";
  byId("business-date").textContent = `Business date ${config.business_date} · ${config.business_timezone}`;
})]).catch((error) => notice(error.message, true));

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
let selected = [];
let uploading = false;
let hosted = false;
let queuedPoll;
let refreshSession;
let groupId;
const pending = (status) => status === "QUEUED" || status === "PROCESSING";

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
  let response = await fetch(url, options);
  if (response.status === 401 && hosted && url.startsWith("/api/")) {
    refreshSession ??= fetch("/api/auth/refresh", {method: "POST"}).finally(() => { refreshSession = undefined; });
    if ((await refreshSession).ok) response = await fetch(url, options);
    if (response.status === 401) {
      location.replace("/login");
      throw new Error("Sign in to continue.");
    }
  }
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
  const item = node("span", {QUEUED: "Queued", PROCESSING: "Processing"}[status] ?? labels[status], "pill");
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
    const count = status === "PENDING" ? (snapshot.counts.QUEUED ?? 0) + (snapshot.counts.PROCESSING ?? 0)
      : status ? snapshot.counts[status] ?? 0 : snapshot.total;
    button.append(node("strong", count), node("span", label));
    button.addEventListener("click", () => {
      byId("filter").value = status;
      render();
      byId("metrics").querySelector(`[data-status="${status}"]`).focus();
    });
    return button;
  }));
  const visible = snapshot.invoices.filter((row) => !current || row.status === current || (current === "PENDING" && pending(row.status)));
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
    open.disabled = pending(row.status);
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
  clearTimeout(queuedPoll);
  if (hosted && snapshot.invoices.some((row) => pending(row.status))) {
    queuedPoll = setTimeout(() => refresh().catch((error) => notice(error.message, true)), 3000);
  }
}

function select(files) {
  const list = Array.from(files);
  if (list.length > 10) { notice("Select up to 10 invoices per batch.", true); return; }
  selected = list.map((file) => ({file, id: hosted ? crypto.randomUUID() : null}));
  groupId = hosted ? crypto.randomUUID() : null;
  byId("combine").checked = false;
  renderSelection();
}

function renderSelection() {
  const list = byId("selected-files");
  list.hidden = !hosted || selected.length < 2;
  list.replaceChildren(...selected.map((item, index) => {
    const entry = node("li", item.file.name);
    for (const [label, offset] of [["Up", -1], ["Down", 1]]) {
      const move = node("button", label, "text-button");
      move.type = "button";
      move.disabled = uploading || index + offset < 0 || index + offset >= selected.length;
      move.setAttribute("aria-label", `Move ${item.file.name} ${label.toLowerCase()}`);
      move.addEventListener("click", () => {
        const other = index + offset;
        [selected[index], selected[other]] = [selected[other], selected[index]];
        groupId = crypto.randomUUID();
        renderSelection();
        list.children[other].querySelectorAll("button")[offset === -1 ? 0 : 1].focus();
      });
      entry.append(move);
    }
    return entry;
  }));
  byId("combine-row").hidden = !hosted || selected.length < 2 || selected.length > 6 ||
    selected.some(({file}) => !/\.(png|jpe?g)$/i.test(file.name));
  byId("combine").disabled = uploading;
  byId("file-label").textContent = selected.length > 1 ? `${selected.length} files selected` :
    selected[0]?.file.name ?? (hosted ? "Choose or drop invoices" : "Choose or drop an invoice");
  byId("upload-button").disabled = !selected.length || uploading;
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
        select([new File([await response.blob()], item.file)]);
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
      if (!hosted) form.append(reviewer);
      form.append(note, submit, error);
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

byId("file").addEventListener("change", (event) => select(event.target.files));
byId("filter").addEventListener("change", render);
byId("close-detail").addEventListener("click", () => byId("detail").close());
byId("samples-button").addEventListener("click", () => samplesVisible(byId("sample-list").hidden));
const drop = byId("drop");
drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("drag"); });
drop.addEventListener("dragleave", () => drop.classList.remove("drag"));
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  drop.classList.remove("drag");
  if (!uploading) select(Array.from(event.dataTransfer.files).slice(0, hosted ? undefined : 1));
});

async function sendInvoice(items, id) {
  const data = new FormData();
  data.append("file", items[0].file);
  if (hosted) {
    data.append("request_id", id);
    for (const {file} of items.slice(1)) data.append("pages", file);
  }
  return api("/api/invoices", {method: "POST", body: data});
}

byId("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selected.length || uploading) return;
  uploading = true;
  const button = byId("upload-button");
  renderSelection();
  byId("file").disabled = true;
  byId("samples-button").disabled = true;
  button.textContent = hosted ? "Uploading…" : "Extracting…";
  notice("");
  try {
    byId("filter").value = "";
    if (hosted) {
      const combined = !byId("combine-row").hidden && byId("combine").checked;
      const groups = combined ? [{items: selected, id: groupId}] : selected.map((item) => ({items: [item], id: item.id}));
      const failures = [];
      const retryFiles = [];
      for (const [index, group] of groups.entries()) {
        button.textContent = `Uploading ${index + 1} of ${groups.length}…`;
        try { await sendInvoice(group.items, group.id); }
        catch (error) {
          retryFiles.push(...group.items);
          failures.push(`${group.items[0].file.name}: ${error.message}`);
        }
      }
      selected = retryFiles;
      const accepted = groups.length - failures.length;
      notice([`${accepted} of ${groups.length} invoices queued.`, ...failures].join(" "), failures.length > 0);
      await refresh();
    } else {
      const row = await sendInvoice(selected);
      await refresh();
      notice(row.rejection_reason || `Upload #${row.id} · ${labels[row.status]}.`, row.status === "REJECTED");
      select([]);
      detail(row);
    }
  } catch (error) { notice(error.message, true); }
  finally {
    uploading = false;
    byId("file").disabled = false;
    byId("file").value = "";
    byId("samples-button").disabled = false;
    button.textContent = hosted ? "Process invoices ↗" : "Extract fields ↗";
    renderSelection();
  }
});

async function initialize() {
  const config = await api("/api/config");
  hosted = config.hosted === true;
  byId("mode").textContent = config.ready ? ({vision: "Live · NVIDIA Vision", parse: "Live · NVIDIA Parse", fixture: "Fixture replay"})[config.mode] : "API key missing";
  byId("business-date").textContent = `Business date ${config.business_date} · ${config.business_timezone}`;
  if (hosted) {
    await api("/api/auth/me");
    byId("file").multiple = true;
    byId("sign-out").hidden = false;
    byId("export-link").hidden = false;
    byId("intro-copy").textContent = "Upload a batch, track each invoice, and review flagged fields against the original.";
    byId("upload-button").textContent = "Process invoices ↗";
    labels.PENDING = "In progress";
    const option = node("option", "In progress");
    option.value = "PENDING";
    byId("filter").append(option);
    byId("metrics").classList.add("hosted-metrics");
    renderSelection();
  }
  await Promise.all([refresh(), loadSamples()]);
}

byId("sign-out").addEventListener("click", async () => {
  await fetch("/api/auth/logout", {method: "POST"});
  location.replace("/login");
});
initialize().catch((error) => notice(error.message, true));

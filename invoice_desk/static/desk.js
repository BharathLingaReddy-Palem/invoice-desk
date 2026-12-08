import {categoryLabels, createSpendingDashboard, isVerified} from "./spending.js?v=2.2.1";

const byId = (id) => document.getElementById(id);
const labels = {
  "": "Total uploads", AUTO_PROCESSED: "Auto-processed", NEEDS_HUMAN_REVIEW: "Needs review",
  REVIEW_RESOLVED: "Reviewed", REJECTED: "Rejected",
};
const fieldLabels = {
  vendor_name: "Vendor name", invoice_date: "Invoice date", total_amount: "Total amount (INR)", tax_amount: "Tax amount (INR)",
};
const flaggedField = {
  vendor_name: ["VENDOR_MISSING", "VENDOR_SCRIPT_REVIEW", "VENDOR_UNVERIFIED"], invoice_date: ["DATE_MISSING", "DATE_IN_FUTURE"],
  total_amount: ["TOTAL_MISSING", "TOTAL_UNVERIFIED"], tax_amount: ["TAX_MISSING"],
};
const cash = new Intl.NumberFormat("en-IN", {minimumFractionDigits: 2, maximumFractionDigits: 2});
const pageSize = 10;
const ledgerFields = ["filter", "ledger-search", "ledger-category", "invoice-from", "invoice-to"];
const spending = createSpendingDashboard(showSpendingBills);
let snapshot = {total: 0, counts: {}, invoices: []};
let businessDate;
let ledgerPage = 1;
let selected = [];
let uploading = false;
let hosted = false;
let queuedPoll;
let refreshSession;
let groupId;
let activeBatch;
let batchGroups = [];
let batchView = "";
let invoiceToDelete;
let refreshVersion = 0;
const pending = (status) => ["QUEUED", "PROCESSING", "DELETING"].includes(status);
const extractionFailed = (row) => row.status === "NEEDS_HUMAN_REVIEW" && row.reason_codes.includes("EXTRACTION_UNAVAILABLE");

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
  const content = await response.json().catch(() => null);
  if (!content) {
    throw Object.assign(new Error("The invoice service did not return a response. Try again shortly."),
      {status: response.status});
  }
  if (!response.ok && content.status !== "REJECTED") {
    const details = Array.isArray(content.detail)
      ? content.detail.map((entry) => typeof entry === "string" ? entry : entry.msg).join(" ")
      : content.detail;
    throw Object.assign(new Error(details || "The request could not be completed."), {status: response.status, data: content});
  }
  return content;
}

function pill(status) {
  const item = node("span", {QUEUED: "Queued", PROCESSING: "Processing", DELETING: "Deleting",
    FAILED: "Failed", UPLOADING: "Uploading", DUPLICATE: "Duplicate", SKIPPED: "Skipped"}[status] ?? labels[status], "pill");
  item.dataset.status = status;
  return item;
}

function actionButton(text, label, handler, extraClass = "") {
  const button = node("button", text, `text-button ${extraClass}`.trim());
  button.type = "button";
  if (label) button.setAttribute("aria-label", label);
  button.addEventListener("click", handler);
  return button;
}

function matchesFilters(row, status, query, from, to, category) {
  if (status === "VERIFIED" ? !isVerified(row) :
    status && row.status !== status && !(status === "PENDING" && pending(row.status))) return false;
  if (query && ![row.vendor_name, row.filename].some((value) => value?.toLowerCase().includes(query))) return false;
  if (category && row.category !== category) return false;
  return (!(from || to) || (row.invoice_date && (!from || row.invoice_date >= from) && (!to || row.invoice_date <= to)));
}

function resetLedgerPage() {
  ledgerPage = 1;
  render();
}

function showSpendingBills(from, to, category = "") {
  byId("filter").value = "VERIFIED";
  byId("ledger-search").value = "";
  byId("invoice-from").value = from;
  byId("invoice-to").value = to;
  byId("ledger-category").value = category;
  resetLedgerPage();
  byId("queue-title").focus();
}

function render() {
  const current = byId("filter").value;
  byId("metrics").replaceChildren(...Object.entries(labels).map(([status, label]) => {
    const button = node("button", undefined, "metric");
    button.type = "button";
    button.dataset.status = status;
    button.setAttribute("aria-pressed", current === status);
    const count = status === "PENDING" ? (snapshot.counts.QUEUED ?? 0) + (snapshot.counts.PROCESSING ?? 0) + (snapshot.counts.DELETING ?? 0)
      : status ? snapshot.counts[status] ?? 0 : snapshot.total;
    button.append(node("strong", count), node("span", label));
    button.addEventListener("click", () => {
      byId("filter").value = status;
      resetLedgerPage();
      byId("metrics").querySelector(`[data-status="${status}"]`).focus();
    });
    return button;
  }));
  const query = byId("ledger-search").value.trim().toLowerCase();
  const from = byId("invoice-from").value;
  const to = byId("invoice-to").value;
  const category = byId("ledger-category").value;
  const invalidRange = from && to && from > to;
  const matching = invalidRange ? [] : snapshot.invoices.filter((row) => matchesFilters(row, current, query, from, to, category));
  const pages = Math.max(1, Math.ceil(matching.length / pageSize));
  ledgerPage = Math.min(Math.max(1, ledgerPage), pages);
  const start = (ledgerPage - 1) * pageSize;
  const visible = matching.slice(start, start + pageSize);
  const pageRange = matching.length ? `${start + 1}–${start + visible.length}` : "0";
  byId("queue-note").textContent = invalidRange ? "Choose an end date on or after the start date." :
    `Showing ${pageRange} of ${matching.length} ${matching.length === 1 ? "bill" : "bills"}.`;
  byId("ledger-pagination").hidden = pages === 1;
  byId("ledger-page").textContent = `Page ${ledgerPage} of ${pages}`;
  byId("previous-page").disabled = ledgerPage === 1;
  byId("next-page").disabled = ledgerPage === pages;
  byId("rows").replaceChildren(...visible.map((row) => {
    const tr = node("tr");
    const vendor = node("td");
    vendor.append(node("strong", row.vendor_name || row.filename));
    if (row.vendor_name) vendor.append(node("small", row.filename));
    const status = node("td");
    status.append(pill(row.status));
    const action = node("td");
    const actions = node("div", undefined, "invoice-actions");
    const open = actionButton("Open", `Open invoice ${row.id}: ${row.vendor_name || row.filename}`, () => detail(row));
    open.disabled = pending(row.status);
    actions.append(open);
    if (hosted && !pending(row.status)) {
      actions.append(actionButton("Delete", `Delete invoice ${row.id}: ${row.filename}`, () => askDelete(row), "delete-link"));
    }
    action.append(actions);
    tr.append(vendor, node("td", row.invoice_date || "—"),
      node("td", row.total_amount === null ? "—" : cash.format(row.total_amount)),
      node("td", pending(row.status) || row.status === "REJECTED" ? "—" : categoryLabels[row.category] ?? "Other"), status, action);
    return tr;
  }));
  byId("empty").hidden = visible.length !== 0;
  const storage = snapshot.storage;
  byId("storage-meter").hidden = !storage;
  if (storage) {
    const mebibyte = 1024 * 1024;
    const showKiB = storage.used_bytes > 0 && storage.used_bytes < mebibyte;
    const used = (storage.used_bytes / (showKiB ? 1024 : mebibyte)).toLocaleString(undefined, {maximumFractionDigits: 2});
    byId("storage-label").textContent = `${used} ${showKiB ? "KiB" : "MiB"} of ${storage.limit_bytes / mebibyte} MiB used`;
    byId("storage-progress").max = storage.limit_bytes;
    byId("storage-progress").value = storage.used_bytes;
  }
  renderBatch();
}

async function refresh() {
  const version = ++refreshVersion;
  const latest = await api("/api/invoices");
  if (version !== refreshVersion) return;
  snapshot = latest;
  for (const group of batchGroups) {
    if (group.invoiceId) group.row = undefined;
  }
  activeBatch ??= snapshot.invoices.find((row) => row.batch_id)?.batch_id;
  render();
  spending.render(snapshot.invoices, businessDate);
  clearTimeout(queuedPoll);
  if (hosted && snapshot.invoices.some((row) => pending(row.status))) {
    queuedPoll = setTimeout(() => refresh().catch((error) => notice(error.message, true)), 3000);
  }
}

function askDelete(row) {
  invoiceToDelete = row;
  byId("delete-description").textContent = `“${row.filename}” and its saved fields and review history will be permanently deleted.`;
  byId("delete-error").hidden = true;
  byId("delete-dialog").showModal();
}

async function retryExtraction(row, button) {
  button.disabled = true;
  try {
    await api(`/api/invoices/${row.id}/retry`, {method: "POST"});
    if (byId("detail").open) byId("detail").close();
    notice(`Retry queued for ${row.filename}.`);
    await refresh();
  } catch (error) { notice(error.message, true); }
  finally { button.disabled = false; }
}

function batchStatus(row) {
  if (extractionFailed(row)) return "FAILED";
  if (row.status === "REVIEW_RESOLVED") return "AUTO_PROCESSED";
  return row.status;
}

function renderBatch() {
  const records = snapshot.invoices.filter((row) => row.batch_id && row.batch_id === activeBatch);
  const recordsById = new Map(records.map((row) => [row.id, row]));
  const entries = batchGroups.length ? batchGroups.flatMap((group) => {
    const row = recordsById.get(group.invoiceId) ?? group.row;
    if (group.invoiceId && !row && group.status !== "UPLOADING") return [];
    return [{group, row, name: row?.filename ?? group.name,
      status: row ? batchStatus(row) : group.status, message: group.message}];
  }) : records.map((row) => ({row, name: row.filename, status: batchStatus(row)}));
  byId("batch-panel").hidden = entries.length === 0;
  const signature = JSON.stringify(entries.map(({name, status, message, row, group}) =>
    [name, status, message, row?.id, group?.duplicate?.id, Boolean(group?.items.length)]));
  if (signature === batchView) return;
  batchView = signature;
  const counts = {};
  for (const {status} of entries) {
    const category = pending(status) || status === "UPLOADING" ? "PENDING" : status;
    counts[category] = (counts[category] ?? 0) + 1;
  }
  const reviewLabel = counts.NEEDS_HUMAN_REVIEW === 1 ? "needs review" : "need review";
  const terms = {AUTO_PROCESSED: "processed", NEEDS_HUMAN_REVIEW: reviewLabel, FAILED: "failed",
    REJECTED: "rejected", PENDING: "in progress", DUPLICATE: "awaiting duplicate decision", SKIPPED: "skipped"};
  byId("batch-summary").textContent = Object.entries(terms).filter(([key]) => counts[key])
    .map(([key, label]) => `${counts[key]} ${label}`).join(" · ");
  byId("batch-items").replaceChildren(...entries.map(({group, row, name, status, message}) => {
    const item = node("li");
    item.append(node("strong", name), pill(row?.status === "REVIEW_RESOLVED" ? row.status : status));
    if (row && extractionFailed(row)) {
      item.append(actionButton("Retry", `Retry extraction for ${name}`, (event) => retryExtraction(row, event.currentTarget)));
    } else if (group && status === "FAILED") {
      item.append(actionButton("Retry", `Retry upload for ${name}`, () => submitGroup(group)));
    } else if (group && status === "DUPLICATE") {
      const existing = snapshot.invoices.find((entry) => entry.id === group.duplicate.id) ?? group.duplicate;
      if (!pending(existing.status)) item.append(actionButton("Open existing", `Open existing invoice ${existing.id}`, () => detail(existing)));
      item.append(actionButton("Skip", `Skip duplicate ${name}`, () => {
        group.status = "SKIPPED";
        group.message = "The existing invoice was kept.";
        group.items = [];
        renderBatch();
      }), actionButton("Upload anyway", `Upload duplicate ${name} anyway`, () => submitGroup(group, true)));
    }
    const reason = row?.rejection_reason || message;
    if (reason) item.append(node("p", reason));
    return item;
  }));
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

function categoryOptions() {
  return Object.entries(categoryLabels).map(([value, label]) => {
    const option = node("option", label);
    option.value = value;
    return option;
  });
}

function categoryEditor(row) {
  const container = node("div", undefined, "bill-category-editor");
  const label = node("label", "Category");
  const select = node("select");
  select.id = "bill-category";
  label.htmlFor = select.id;
  const message = node("span", "", "category-status");
  message.setAttribute("role", "status");
  let saved = row.category ?? "other";
  select.append(...categoryOptions());
  select.value = saved;
  select.addEventListener("change", async () => {
    select.disabled = true;
    message.textContent = "Saving…";
    try {
      const updated = await api(`/api/invoices/${row.id}/category`, {
        method: "PATCH", headers: {"Content-Type": "application/json"}, body: JSON.stringify({category: select.value}),
      });
      saved = updated.category;
      row.category = saved;
      snapshot.invoices = snapshot.invoices.map((bill) => bill.id === updated.id ? updated : bill);
      render();
      spending.render(snapshot.invoices, businessDate);
      const period = spending.showBill(updated);
      message.textContent = period ? `Category saved. Charts updated for ${period}.` :
        "Category saved. This bill will count once verified.";
      refresh().catch((error) => notice(error.message, true));
    } catch (error) {
      message.textContent = error.message;
    } finally {
      select.value = saved;
      select.disabled = false;
    }
  });
  container.append(label, select, message);
  return container;
}

function documentPreview(row) {
  const original = node("a", "Open complete original ↗", "original-link");
  original.href = `/api/invoices/${row.id}/document`;
  original.target = "_blank";
  original.rel = "noopener";
  const zoom = node("select", undefined, "preview-zoom");
  zoom.setAttribute("aria-label", "Preview zoom");
  for (const level of [100, 150, 200, 300]) {
    const option = node("option", level === 100 ? "Fit width" : `${level}%`);
    option.value = level;
    zoom.append(option);
  }
  const toolbar = node("div", undefined, "preview-toolbar");
  toolbar.append(original, zoom);
  const viewport = node("div", undefined, "preview-viewport");
  viewport.setAttribute("role", "region");
  viewport.setAttribute("aria-label", "Invoice preview. Scroll to inspect the page.");
  viewport.tabIndex = 0;
  const image = node("img", undefined, "preview");
  image.src = `/api/invoices/${row.id}/preview`;
  image.alt = "First page of the original invoice";
  const error = node("p", "The preview is unavailable. Open the complete original to inspect the file.", "preview-error");
  error.hidden = true;
  image.addEventListener("error", () => {
    image.hidden = true;
    zoom.disabled = true;
    error.hidden = false;
  });
  zoom.addEventListener("change", () => {
    const ratio = Number(zoom.value) / (parseFloat(image.style.width) || 100);
    const top = viewport.scrollTop * ratio;
    const left = viewport.scrollLeft * ratio;
    image.style.width = `${zoom.value}%`;
    viewport.scrollTo(left, top);
  });
  viewport.append(image, error);
  const wrapper = node("div", undefined, "document-preview");
  wrapper.append(toolbar, viewport);
  return wrapper;
}

function detail(row) {
  const dialog = byId("detail");
  byId("detail-id").textContent = `Upload #${row.id} · ${row.filename}`;
  byId("detail-title").textContent = row.vendor_name || "Invoice details";
  const content = byId("detail-content");
  content.replaceChildren();
  const panel = node("div", undefined, "review-panel");
  panel.append(pill(row.status));
  if (hosted && !pending(row.status)) {
    panel.append(actionButton("Delete invoice", `Delete invoice ${row.id}: ${row.filename}`, () => askDelete(row), "delete-link"));
  }
  if (row.status === "REJECTED") {
    panel.append(node("p", row.rejection_reason));
  } else {
    content.append(documentPreview(row));
    const open = row.status === "NEEDS_HUMAN_REVIEW";
    const failed = extractionFailed(row);
    panel.append(node("p", failed ? "Extraction did not finish. Retry it or enter the fields from the original." :
      open ? "Compare the fields with the original. Use a verified corrected copy when the source is wrong." :
      row.status === "REVIEW_RESOLVED" ? `Reviewed by ${row.reviewer}. ${row.review_note}` : "The invoice passed intake validation."));
    if (row.reasons.length && !failed) {
      const reasons = node("ul", undefined, "reasons");
      row.reasons.forEach((reason) => reasons.append(node("li", open ? reason : `At intake · ${reason}`)));
      panel.append(reasons);
    }
    if (hosted && failed) {
      panel.append(actionButton("Retry extraction", null, (event) => retryExtraction(row, event.currentTarget)));
    }
    const form = node("form");
    const fields = node("div", undefined, "fields");
    panel.append(categoryEditor(row));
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
  if (row.status === "REJECTED") content.classList.add("detail-no-preview");
  else content.classList.remove("detail-no-preview");
  content.append(panel);
  if (!dialog.open) dialog.showModal();
}

byId("file").addEventListener("change", (event) => select(event.target.files));
for (const id of ["filter", "ledger-category"]) byId(id).addEventListener("change", resetLedgerPage);
for (const id of ["ledger-search", "invoice-from", "invoice-to"]) byId(id).addEventListener("input", resetLedgerPage);
byId("ledger-category").append(...categoryOptions());
for (const [id, offset] of [["previous-page", -1], ["next-page", 1]]) {
  byId(id).addEventListener("click", () => {
    ledgerPage += offset;
    render();
    if (byId(id).disabled) byId("ledger-page").focus();
  });
}
byId("clear-filters").addEventListener("click", () => {
  for (const id of ledgerFields) byId(id).value = "";
  resetLedgerPage();
  byId("ledger-search").focus();
});
byId("close-detail").addEventListener("click", () => byId("detail").close());
byId("cancel-delete").addEventListener("click", () => byId("delete-dialog").close());
byId("delete-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const row = invoiceToDelete;
  const button = byId("confirm-delete");
  const errorBox = byId("delete-error");
  button.disabled = true;
  errorBox.hidden = true;
  try {
    await api(`/api/invoices/${row.id}`, {method: "DELETE"});
    byId("delete-dialog").close();
    if (byId("detail").open) byId("detail").close();
    notice(`Deletion requested for ${row.filename}.`);
    await refresh();
  } catch (error) {
    if (byId("delete-dialog").open) {
      errorBox.textContent = error.message;
      errorBox.hidden = false;
    } else notice(error.message, true);
  } finally { button.disabled = false; }
});
const drop = byId("drop");
drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("drag"); });
drop.addEventListener("dragleave", () => drop.classList.remove("drag"));
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  drop.classList.remove("drag");
  if (!uploading) select(Array.from(event.dataTransfer.files).slice(0, hosted ? undefined : 1));
});

async function sendInvoice(items, group) {
  const data = new FormData();
  data.append("file", items[0].file);
  if (hosted) {
    data.append("request_id", group.id);
    data.append("batch_id", group.batchId);
    if (group.allowDuplicate) data.append("allow_duplicate", "true");
    for (const {file} of items.slice(1)) data.append("pages", file);
  }
  return api("/api/invoices", {method: "POST", body: data});
}

async function submitGroup(group, allowDuplicate = false) {
  group.allowDuplicate ||= allowDuplicate;
  group.status = "UPLOADING";
  group.message = "";
  renderBatch();
  try {
    const row = await sendInvoice(group.items, group);
    group.invoiceId = row.id;
    group.row = row;
    group.status = row.status;
    group.items = [];
  } catch (error) {
    if (error.data?.code === "DUPLICATE") {
      group.status = "DUPLICATE";
      group.duplicate = error.data.invoice;
      group.message = `Matches your upload #${group.duplicate.id} · ${group.duplicate.filename}.`;
    } else {
      group.status = [413, 415, 422].includes(error.status) ? "REJECTED" : "FAILED";
      group.message = error.message;
      if (group.status === "REJECTED") group.items = [];
    }
  }
  renderBatch();
  try { await refresh(); }
  catch (error) { notice(error.message, true); }
}

byId("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!selected.length || uploading) return;
  uploading = true;
  const button = byId("upload-button");
  renderSelection();
  byId("file").disabled = true;
  button.textContent = hosted ? "Uploading…" : "Extracting…";
  notice("");
  try {
    byId("filter").value = "";
    ledgerPage = 1;
    if (hosted) {
      const combined = !byId("combine-row").hidden && byId("combine").checked;
      const groups = combined ? [{items: selected, id: groupId}] : selected.map((item) => ({items: [item], id: item.id}));
      activeBatch = crypto.randomUUID();
      batchGroups = groups.map((group) => ({...group, batchId: activeBatch, status: "UPLOADING",
        name: combined ? `${group.items.length} images in one invoice` : group.items[0].file.name}));
      renderBatch();
      for (const [index, group] of batchGroups.entries()) {
        button.textContent = `Uploading ${index + 1} of ${batchGroups.length}…`;
        await submitGroup(group);
      }
      select([]);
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
    button.textContent = hosted ? "Process invoices ↗" : "Extract fields ↗";
    renderSelection();
  }
});

async function initialize() {
  const config = await api("/api/config");
  businessDate = config.business_date;
  hosted = config.hosted === true;
  if (!config.ready) notice("Automatic extraction is unavailable. You can still review saved invoices.", true);
  byId("business-date").textContent = `Business date ${config.business_date} · ${config.business_timezone}`;
  if (hosted) {
    await api("/api/auth/me");
    byId("file").multiple = true;
    byId("sign-out").hidden = false;
    byId("export-link").hidden = false;
    byId("upload-button").textContent = "Process invoices ↗";
    labels.PENDING = "In progress";
    const option = node("option", "In progress");
    option.value = "PENDING";
    byId("filter").append(option);
    byId("metrics").classList.add("hosted-metrics");
    renderSelection();
  }
  await refresh();
}

byId("sign-out").addEventListener("click", async () => {
  await fetch("/api/auth/logout", {method: "POST"});
  location.replace("/login");
});
initialize().catch((error) => notice(error.message, true));

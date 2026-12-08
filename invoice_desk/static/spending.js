const byId = (id) => document.getElementById(id);
const dayFormat = new Intl.DateTimeFormat("en-IN", {day: "numeric", month: "short", timeZone: "UTC"});
const monthFormat = new Intl.DateTimeFormat("en-IN", {month: "short", timeZone: "UTC"});
const monthYearFormat = new Intl.DateTimeFormat("en-IN", {month: "long", year: "numeric", timeZone: "UTC"});
const weekdayFormat = new Intl.DateTimeFormat("en-IN", {weekday: "short", timeZone: "UTC"});
const rupees = new Intl.NumberFormat("en-IN");
const colors = ["#316b50", "#ba713c", "#70875c", "#497c87", "#aa935d"];
export const categoryLabels = {
  groceries: "Groceries", utilities: "Utilities", shopping: "Shopping", travel: "Travel", other: "Other",
};

export const isVerified = (bill) => ["AUTO_PROCESSED", "REVIEW_RESOLVED"].includes(bill.status);

const dateAt = (value) => new Date(`${value}T00:00:00Z`);
const iso = (value) => value.toISOString().slice(0, 10);
const shift = (date, days) => new Date(date.getTime() + days * 86400000);
const monthStart = (date, offset = 0) => new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + offset, 1));
const weekOffset = (date) => (date.getUTCDay() + 6) % 7;

function periodRange(period, today, year = today.getUTCFullYear()) {
  if (period === "week") {
    const start = shift(today, -weekOffset(today));
    return [start, shift(start, 6)];
  }
  if (period === "month") return [monthStart(today), shift(monthStart(today, 1), -1)];
  return [new Date(Date.UTC(year, 0, 1)), new Date(Date.UTC(year, 11, 31))];
}

function buckets(period, start, end) {
  const intervals = [];
  for (let date = start; date <= end;) {
    const next = period === "year" ? monthStart(date, 1) : shift(date, period === "month" ? 7 - weekOffset(date) : 1);
    const last = next > end ? end : shift(next, -1);
    const label = (period === "year" ? monthFormat : period === "month" ? dayFormat : weekdayFormat).format(date);
    intervals.push({from: iso(date), to: iso(last), label});
    date = next;
  }
  return intervals;
}

function amountCents(amount) {
  const match = String(amount).match(/^(\d+)(?:\.(\d{1,2}))?$/);
  if (!match) return null;
  return BigInt(match[1]) * 100n + BigInt((match[2] ?? "").padEnd(2, "0"));
}

function money(amount) {
  return `₹${rupees.format(amount / 100n)}.${String(amount % 100n).padStart(2, "0")}`;
}

function inRange(bill, from, to) {
  return bill.invoice_date >= from && bill.invoice_date <= to;
}

const sum = (entries) => entries.reduce((total, entry) => total + entry.cents, 0n);
const billCount = (count) => `${count} ${count === 1 ? "bill" : "bills"}`;

function renderTrend(period, start, end, entries, filter) {
  byId("spending-empty").hidden = entries.length > 0;
  byId("spending-trend").hidden = entries.length === 0;
  const columns = buckets(period, start, end).map((bucket) => ({...bucket,
    total: sum(entries.filter((bill) => inRange(bill, bucket.from, bucket.to))),
  }));
  const maximum = columns.reduce((largest, bucket) => bucket.total > largest ? bucket.total : largest, 0n);
  byId("spending-scale").textContent = money(maximum);
  const bars = byId("spending-bars");
  bars.style.setProperty("--bar-count", columns.length);
  bars.replaceChildren(...columns.map(({from, to, label, total}) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "spending-bar";
    const dates = from === to ? dayFormat.format(dateAt(from)) :
      `${dayFormat.format(dateAt(from))} to ${dayFormat.format(dateAt(to))}`;
    button.setAttribute("aria-label", `${dates} · ${money(total)}`);
    button.title = `${dates} · ${money(total)}`;
    button.addEventListener("click", () => filter(from, to));
    const track = document.createElement("span");
    track.className = "spending-bar-track";
    const fill = document.createElement("span");
    fill.className = "spending-bar-fill";
    fill.style.height = `${maximum ? Number(total) / Number(maximum) * 100 : 0}%`;
    track.append(fill);
    const caption = document.createElement("span");
    caption.className = "spending-bar-label";
    caption.textContent = label;
    button.append(track, caption);
    return button;
  }));
}

function renderCategories(entries, from, to, filter) {
  const grandTotal = sum(entries);
  let limit = 0;
  const slices = Object.entries(categoryLabels).map(([category, label], index) => {
    const bills = entries.filter((entry) => entry.category === category);
    const total = sum(bills);
    const start = limit;
    if (grandTotal) limit += Number(total) / Number(grandTotal) * 360;
    return {category, label, color: colors[index], start, end: limit, total, count: bills.length};
  });
  const donut = byId("category-donut");
  const parts = slices.filter((slice) => slice.end > slice.start);
  donut.style.background = parts.length ? `conic-gradient(${parts.map(({color, start, end}) => `${color} ${start}deg ${end}deg`).join(", ")})` : "";
  donut.classList.toggle("has-slices", parts.length > 0);
  donut.onclick = (event) => {
    const box = donut.getBoundingClientRect();
    const x = event.clientX - box.left - box.width / 2;
    const y = event.clientY - box.top - box.height / 2;
    const radius = Math.hypot(x, y);
    if (!parts.length || radius < box.width * 0.30 || radius > box.width / 2) return;
    const angle = (Math.atan2(x, -y) * 180 / Math.PI + 360) % 360;
    const slice = parts.find(({end}) => angle < end);
    if (slice) filter(from, to, slice.category);
  };
  byId("category-legend").replaceChildren(...slices.map(({category, label, color, total, count}) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "category-key";
    button.style.setProperty("--category-color", color);
    button.setAttribute("aria-label", `${label} · ${money(total)} · ${billCount(count)}`);
    const name = document.createElement("span");
    name.textContent = label;
    const amount = document.createElement("strong");
    amount.textContent = money(total);
    button.append(name, amount);
    button.addEventListener("click", () => filter(from, to, category));
    return button;
  }));
}

export function createSpendingDashboard(filter) {
  let selection;
  let entries = [];
  let today;
  let availableYears = [];
  const cards = Array.from(byId("spending-cards").querySelectorAll("button"));
  const yearSelect = byId("spending-year");

  function activePeriod() {
    if (selection) return selection;
    const [start, end] = periodRange("month", today);
    const thisYear = today.getUTCFullYear();
    if (!entries.length || entries.some((bill) => inRange(bill, iso(start), iso(end)))) {
      return {period: "month", year: thisYear};
    }
    const latestBillYear = Math.max(...entries.map((bill) => Number(bill.invoice_date.slice(0, 4))));
    return {period: "year", year: latestBillYear};
  }

  function drawCharts() {
    const {period, year} = activePeriod();
    const [start, end] = periodRange(period, today, year);
    const from = iso(start);
    const to = iso(end);
    const matching = entries.filter((entry) => inRange(entry, from, to));
    const range = start.getUTCFullYear() === end.getUTCFullYear()
      ? `${dayFormat.format(start)} – ${dayFormat.format(end)} ${end.getUTCFullYear()}` : `${from} – ${to}`;
    byId("spending-period-note").textContent = `Charts · ${range}`;
    byId("spending-empty").textContent = entries.length
      ? "No verified bills in this period. Choose another period to see your bills."
      : "No verified bills yet.";
    for (const card of cards) {
      card.setAttribute("aria-pressed", card.dataset.period === period && year === today.getUTCFullYear());
    }
    yearSelect.value = period === "year" ? String(year) : "";
    renderTrend(period, start, end, matching, filter);
    renderCategories(matching, from, to, filter);
  }

  for (const card of cards) {
    card.addEventListener("click", () => {
      selection = {period: card.dataset.period, year: today.getUTCFullYear()};
      drawCharts();
    });
  }
  yearSelect.addEventListener("change", () => {
    selection = {period: "year", year: Number(yearSelect.value)};
    drawCharts();
  });

  function render(bills, businessDate) {
    today = dateAt(businessDate);
    entries = bills.filter(isVerified).map((bill) => ({...bill, cents: amountCents(bill.total_amount)}))
      .filter((bill) => bill.invoice_date && bill.cents !== null);
    const years = [...new Set([today.getUTCFullYear(), ...entries.map((bill) => Number(bill.invoice_date.slice(0, 4)))])]
      .sort((a, b) => b - a);
    if (years.join() !== availableYears.join()) {
      yearSelect.replaceChildren(new Option("Choose year", "", true, true), ...years.map((year) => new Option(year, year)));
      yearSelect.options[0].disabled = true;
      availableYears = years;
    }
    byId("spending-year-control").hidden = years.length < 2;
    if (selection && !years.includes(selection.year)) selection = undefined;
    const awaiting = bills.filter((bill) => bill.status === "NEEDS_HUMAN_REVIEW").length;
    const review = byId("spending-review");
    review.hidden = awaiting === 0;
    review.textContent = `${billCount(awaiting)} awaiting review`;
    for (const card of cards) {
      const [start, end] = periodRange(card.dataset.period, today);
      const matching = entries.filter((entry) => inRange(entry, iso(start), iso(end)));
      card.querySelector("strong").textContent = money(sum(matching));
      card.querySelector("small").textContent = billCount(matching.length);
    }
    drawCharts();
    byId("spending").hidden = false;
  }

  function showBill(bill) {
    if (!isVerified(bill) || !bill.invoice_date || amountCents(bill.total_amount) === null) return null;
    const {period, year} = activePeriod();
    const [start, end] = periodRange(period, today, year);
    if (!inRange(bill, iso(start), iso(end))) {
      selection = {period: "year", year: Number(bill.invoice_date.slice(0, 4))};
      drawCharts();
      return String(selection.year);
    }
    return period === "year" ? String(year) : period === "month" ? monthYearFormat.format(today) : "this week";
  }

  return {render, showBill};
}

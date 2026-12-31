(() => {
  const money = (n) => n.toLocaleString("en-US", { style: "currency", currency: "USD" });
  const percent = (n) => `${n < 0 ? "−" : "+"}${Math.abs(n).toFixed(2)}%`;
  const getJSON = async (url) => {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  };

  const historyUrl = document.querySelector("[data-history-url]")?.dataset.historyUrl;
  const histories = {};
  const getHistory = (days) => histories[days] ??= getJSON(`${historyUrl}?days=${days}`)
    .then((data) => data.points)
    .catch((error) => { delete histories[days]; throw error; });

  // --- Welcome popup, once per visit ----------------------------------------
  const welcome = document.querySelector("[data-welcome]");
  let seen = false;
  try { seen = sessionStorage.getItem("welcomed") === "1"; } catch { /* storage blocked: show it */ }
  if (welcome && !seen) {
    welcome.showModal();
    welcome.addEventListener("close", () => {
      try { sessionStorage.setItem("welcomed", "1"); } catch { /* shown again next page */ }
    });
  }

  // --- Trade form ---------------------------------------------------------
  const form = document.querySelector("[data-trade]");
  let updateEstimate = () => {};
  if (form) {
    const amount = form.elements.amount;
    const everything = form.querySelector("[data-everything]");
    const hint = form.querySelector("[data-estimate]");
    const submit = form.querySelector("[data-submit]");
    const selling = () => form.elements.side.value === "sell";
    const available = () => Number(selling() ? form.dataset.btcValue : form.dataset.cash);

    updateEstimate = () => {
      const price = Number(form.dataset.price);
      if (everything.value) amount.value = available().toFixed(2);
      const usd = Number(amount.value);
      submit.textContent = selling() ? "Sell BTC" : "Buy BTC";
      hint.textContent = usd > 0 && price > 0
        ? `About ${(usd / price).toFixed(8)} BTC`
        : `You have ${money(available())} to ${selling() ? "sell" : "spend"}.`;
    };
    amount.addEventListener("input", () => { everything.value = ""; amount.min = "1"; updateEstimate(); });
    form.querySelector("[data-max]").addEventListener("click", () => {
      everything.value = "1";
      amount.min = "0"; // lets someone sell holdings worth under $1
      updateEstimate();
    });
    form.querySelectorAll("[name=side]").forEach((radio) => radio.addEventListener("change", () => {
      everything.value = ""; amount.value = ""; amount.min = "1"; updateEstimate();
    }));
    form.addEventListener("submit", () => { submit.disabled = true; });
    // Restore the button when the browser brings this page back from its cache.
    window.addEventListener("pageshow", (event) => { if (event.persisted) location.reload(); });
    updateEstimate();
  }

  // --- Live price ---------------------------------------------------------
  const priceEls = document.querySelectorAll("[data-live-price]");
  if (priceEls.length) {
    setInterval(async () => {
      if (document.hidden) return;
      try {
        const quote = await getJSON(document.body.dataset.priceUrl);
        priceEls.forEach((el) => { el.textContent = money(quote.price); });
        document.querySelectorAll("[data-live-change]").forEach((el) => {
          el.textContent = `${percent(quote.change)} in 24 hours`;
          el.classList.toggle("up", quote.change >= 0);
          el.classList.toggle("down", quote.change < 0);
        });
        if (form) {
          form.dataset.price = quote.price;
          form.dataset.btcValue = Math.round(Number(form.dataset.btc) * quote.price * 100) / 100;
          updateEstimate();
        }
      } catch { /* keep the last price; the server refuses trades on stale data */ }
    }, 60000);
  }

  // --- Live leaderboard ---------------------------------------------------
  const board = document.querySelector("[data-board]");
  if (board) {
    setInterval(async () => {
      if (document.hidden || board.contains(document.activeElement)) return;
      try {
        const response = await fetch(board.dataset.board, { redirect: "error" });
        if (!response.ok) return;
        const known = new Set([...board.querySelectorAll("[data-trade-id]")].map((el) => el.dataset.tradeId));
        board.innerHTML = await response.text(); // our own server-rendered, escaped template
        board.querySelectorAll("[data-trade-id]").forEach((el) => {
          if (!known.has(el.dataset.tradeId)) el.classList.add("new");
        });
      } catch { /* try again next time */ }
    }, 10000);
  }

  // --- Homepage: market moves and "what if" --------------------------------
  document.querySelectorAll("[data-move]").forEach(async (el) => {
    try {
      const points = await getHistory(Number(el.dataset.move));
      const change = (points.at(-1)[1] / points[0][1] - 1) * 100;
      el.textContent = percent(change);
      el.className = `delta ${change < 0 ? "down" : "up"}`;
    } catch { el.textContent = "Unavailable"; }
  });

  const whatif = document.querySelector("[data-whatif]");
  if (whatif) {
    const form = whatif.querySelector("form"), amount = whatif.querySelector("#whatif-amount");
    const answer = whatif.querySelector("[data-answer]"), detail = whatif.querySelector("[data-answer-detail]");
    let latest = 0;
    const update = async () => {
      const mine = ++latest, usd = Number(amount.value);
      if (!(usd > 0 && usd <= 1000000)) {
        answer.textContent = "…"; detail.textContent = "Enter an amount from $1 to $1,000,000."; return;
      }
      try {
        const points = await getHistory(Number(form.elements.ago.value));
        if (mine !== latest) return;
        const [then, price] = points[0], now = (usd * points.at(-1)[1]) / price, gain = now - usd;
        const date = new Date(then).toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });
        answer.textContent = money(now);
        detail.textContent = `A ${gain < 0 ? "loss" : "gain"} of ${money(Math.abs(gain))} (${percent((gain / usd) * 100)}) since ${date}, when Bitcoin was ${money(price)}.`;
      } catch {
        if (mine === latest) { answer.textContent = "Unavailable"; detail.textContent = "Past prices didn't load. Try again in a minute."; }
      }
    };
    form.addEventListener("input", update);
    form.addEventListener("submit", (event) => event.preventDefault());
    update();
  }

  // --- Chart --------------------------------------------------------------
  const chart = document.querySelector(".chart");
  if (!chart) return;
  const plot = chart.querySelector("[data-plot]");
  const change = chart.querySelector("[data-change]");
  const table = chart.querySelector("[data-table]");
  const NS = "http://www.w3.org/2000/svg";
  let points = [], days = 30, request = 0;

  const node = (name, attrs, text) => {
    const el = document.createElementNS(NS, name);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const when = (ms, full) => new Date(ms).toLocaleString("en-US",
    days === 1 && !full ? { hour: "numeric", minute: "2-digit" }
      : full && days <= 90 ? { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }
        : days === 365 ? { month: "short", day: full ? "numeric" : undefined, year: full ? "numeric" : "2-digit" }
          : { month: "short", day: "numeric" });

  function ticks(low, high) {
    const rough = (high - low) / 4, power = 10 ** Math.floor(Math.log10(rough));
    const step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= rough);
    const out = [];
    for (let v = Math.ceil(low / step) * step; v <= high; v += step) out.push(v);
    return out;
  }

  function draw() {
    if (!points.length) return;
    const W = plot.clientWidth, H = plot.clientHeight, left = 56, right = 12, top = 12, bottom = 28;
    const prices = points.map((p) => p[1]);
    let low = Math.min(...prices), high = Math.max(...prices);
    const pad = (high - low || high * 0.01) * 0.08;
    low -= pad; high += pad;
    const t0 = points[0][0], t1 = points.at(-1)[0];
    const x = (t) => left + ((t - t0) / (t1 - t0)) * (W - left - right);
    const y = (p) => top + ((high - p) / (high - low)) * (H - top - bottom);

    const svg = node("svg", { viewBox: `0 0 ${W} ${H}`, tabindex: 0, role: "img",
      "aria-label": `Bitcoin price from ${when(t0, true)} to ${when(t1, true)}: ${money(prices[0])} to ${money(prices.at(-1))}. Use the arrow keys to read values.` });
    for (const v of ticks(low, high)) {
      svg.append(node("line", { class: "grid", x1: left, x2: W - right, y1: y(v), y2: y(v) }));
      svg.append(node("text", { x: left - 8, y: y(v) + 4, "text-anchor": "end" },
        `$${(v / 1000).toLocaleString("en-US", { maximumFractionDigits: 2 })}K`));
    }
    const labels = W < 480 ? 3 : 5;
    for (let i = 0; i < labels; i++) {
      const t = t0 + ((t1 - t0) * i) / (labels - 1);
      svg.append(node("text", { x: x(t), y: H - 6, "text-anchor": i === 0 ? "start" : i === labels - 1 ? "end" : "middle" }, when(t)));
    }
    const path = points.map(([t, p], i) => `${i ? "L" : "M"}${x(t).toFixed(1)},${y(p).toFixed(1)}`).join("");
    svg.append(node("path", { class: "area", d: `${path}L${x(t1)},${H - bottom}L${left},${H - bottom}Z` }));
    svg.append(node("path", { class: "line", d: path }));
    const cross = node("line", { class: "cross", y1: top, y2: H - bottom, visibility: "hidden" });
    const dot = node("circle", { class: "dot", r: 5, cx: x(t1), cy: y(prices.at(-1)) });
    svg.append(cross, dot);

    const tip = document.createElement("div");
    tip.className = "tip"; tip.hidden = true;
    const value = document.createElement("strong"), date = document.createElement("span");
    tip.append(value, date);
    let at = points.length - 1;
    const show = (i) => {
      at = Math.max(0, Math.min(points.length - 1, i));
      const [t, p] = points[at], px = x(t);
      cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", "visible");
      dot.setAttribute("cx", px); dot.setAttribute("cy", y(p));
      value.textContent = money(p); date.textContent = when(t, true);
      tip.hidden = false;
      const width = tip.offsetWidth;
      tip.style.left = `${px + 12 + width > W ? px - width - 12 : px + 12}px`;
    };
    const hide = () => {
      tip.hidden = true; cross.setAttribute("visibility", "hidden"); at = points.length - 1;
      dot.setAttribute("cx", x(t1)); dot.setAttribute("cy", y(prices.at(-1)));
    };
    const track = (event) => {
      const t = t0 + ((event.clientX - svg.getBoundingClientRect().left - left) / (W - left - right)) * (t1 - t0);
      let best = 0;
      points.forEach((p, i) => { if (Math.abs(p[0] - t) < Math.abs(points[best][0] - t)) best = i; });
      show(best);
    };
    svg.addEventListener("pointermove", track);
    svg.addEventListener("pointerdown", track);
    svg.addEventListener("pointerleave", hide);
    svg.addEventListener("focus", () => { if (svg.matches(":focus-visible")) show(at); });
    svg.addEventListener("blur", hide);
    svg.addEventListener("keydown", (event) => {
      const move = { ArrowLeft: -1, ArrowRight: 1, Home: -Infinity, End: Infinity }[event.key];
      if (move) { event.preventDefault(); show(at + move); }
    });
    plot.replaceChildren(svg, tip);
  }

  function fillTable() {
    const el = document.createElement("table");
    const head = el.createTHead().insertRow();
    for (const name of ["Date", "Price"]) {
      const th = document.createElement("th"); th.scope = "col"; th.textContent = name; head.append(th);
    }
    const body = el.createTBody();
    for (const [t, p] of [...points].reverse()) {
      const row = body.insertRow();
      row.insertCell().textContent = when(t, true);
      row.insertCell().textContent = money(p);
    }
    table.replaceChildren(el);
  }

  async function load(next) {
    const mine = ++request;
    chart.querySelectorAll("[data-days]").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.days) === next)));
    plot.classList.add("loading");
    try {
      const loaded = await getHistory(next);
      if (mine !== request) return;
      points = loaded; days = next;
      const first = points[0][1], last = points.at(-1)[1];
      const span = { 1: "24 hours", 365: "year" }[days] || `${days} days`;
      change.textContent = `${percent(((last - first) / first) * 100)} over the last ${span}`;
      draw(); fillTable();
    } catch {
      if (mine !== request) return;
      points = [];
      const note = document.createElement("p");
      note.className = "plot-note";
      note.textContent = "Price history is unavailable right now. Try again in a minute.";
      plot.replaceChildren(note); table.replaceChildren(); change.textContent = "";
    }
    plot.classList.remove("loading");
  }

  chart.querySelectorAll("[data-days]").forEach((b) => b.addEventListener("click", () => load(Number(b.dataset.days))));
  let width = plot.clientWidth;
  new ResizeObserver(() => { if (plot.clientWidth !== width) { width = plot.clientWidth; draw(); } }).observe(plot);
  load(30);
})();

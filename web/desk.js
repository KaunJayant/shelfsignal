function resultReason(advice) {
  if (advice.reason === "infeasible")
    return `Your minimum price is ${currency(advice.floor)}, above your ${state.max_change}% change limit of ${currency(advice.change_bounds[1])}.`;
  return advice.explanation;
}
function flowView() {
  const p = state.product,
    step = state.step;
  const guide = `<div class="stepper" aria-label="Progress"><span class="${step === 0 ? "active" : ""}">1. Your product</span><span class="${step === 1 ? "active" : ""}">2. Other stores</span><span class="${step === 2 ? "active" : ""}">3. Your price</span></div>`;
  const heading = `<div class="flow-head"><a href="#home" class="quiet">← ShelfSignal</a><a href="#saved" class="quiet">${window.SHELFSIGNAL_DEMO ? "My products" : "My products and tracked links"}</a><h1>${["Your product", "Add store offers", "Check the matches"][step]}</h1><p>${["Tell us what you sell and what it costs you.", "Add prices for the same item from other stores.", "Only offers you confirm can affect your suggested price."][step]}</p></div>`;
  if (step === 0)
    return `<section class="seller-flow">${guide}${heading}<form id="product-form" class="flow-card">
  <label>Product name<input name="title" required maxlength="240" value="${escapeHTML(p.title)}" placeholder="Product name and model"></label>
  <div class="flow-grid"><label>My price<input name="price" type="number" step="0.01" min="0.01" required value="${escapeHTML(p.price)}"></label><label>Cost<input name="cost" type="number" step="0.01" min="0" required value="${escapeHTML(p.cost)}"></label></div>
  <label>Currency<select name="currency">${["USD", "INR", "GBP", "EUR"].map((c) => `<option ${p.currency === c ? "selected" : ""}>${c}</option>`).join("")}</select></label>
  <details><summary>Pricing rules and costs</summary><p class="muted">Estimated profit. Selling price includes GST. Product cost excludes GST.</p><div class="flow-grid"><label>Minimum margin %<input name="margin" type="number" min="0" max="95" value="${state.margin}"></label><label>Max price change %<input name="max_change" type="number" min="0" max="100" value="${state.max_change}"></label><label>Marketplace fee %<input name="fee" type="number" step="0.01" min="0" max="99" value="${state.fee}"></label><label>Shipping per order<input name="shipping" type="number" step="0.01" min="0" value="${state.shipping}"></label><label>GST %<input name="gst" type="number" step="0.01" min="0" max="100" value="${state.gst}"></label></div></details>
  <button class="primary" type="submit">Continue to offers</button></form></section>`;
  if (step === 1)
    return `<section class="seller-flow">${guide}${heading}${state.sample ? '<p class="sample-tag">Sample data</p>' : ""}
  <div class="flow-card">${window.SHELFSIGNAL_DEMO ? "<p>Link import works in the local version.</p>" : `<form id="offer-form"><label>Product link<input name="url" type="url" required placeholder="https://store.example/product"></label><button type="submit">Add link</button></form>`}
  <details><summary>Enter an offer yourself</summary><form id="manual-form"><label>Store<input name="store" required maxlength="80"></label><label>Product name<input name="title" required maxlength="240"></label><label>Price<input name="price" type="number" step="0.01" min="0.01" required></label><label>Stock<select name="in_stock"><option value="true">In stock</option><option value="false">Out of stock</option></select></label><button type="submit">Add offer</button></form></details>
  <details><summary>Import CSV</summary><p class="muted">Columns: store, offer_title, offer_price, in_stock, currency</p><form id="csv-form"><input type="file" accept=".csv,text/csv" required><button type="submit">Import offers</button></form></details></div>
  <div class="flow-card"><h2>Offers added (${state.offers.length})</h2>${state.offers.map((o, i) => `<div class="offer-line"><span>${escapeHTML(o.store)}<small>${escapeHTML(o.title)}${o.in_stock === false ? " · Out of stock" : ""}</small></span><strong>${currency(o.price)}</strong><button type="button" class="quiet" data-action="remove" data-index="${i}">Remove</button></div>`).join("") || '<p class="muted">Add at least one offer to continue.</p>'}</div>
  <div class="flow-actions"><button type="button" class="quiet" data-action="back">Back</button><button type="button" class="primary" id="to-confirm" ${state.offers.length ? "" : "disabled"} data-action="next">Review matches</button></div></section>`;
  const advice = state.result?.advice;
  return `<section class="seller-flow">${guide}${heading}${state.sample ? '<p class="sample-tag">Sample data</p>' : ""}
  <form id="confirm-form"><div class="flow-card"><div class="flow-actions"><h2>Are these the same item?</h2><button type="button" class="quiet" data-action="tick-likely">Tick all likely matches</button></div>${state.offers.map((o, i) => `<div class="offer-line"><label class="confirm-line"><input type="checkbox" data-confirm="${i}" ${o.confirmed ? "checked" : ""} ${o.in_stock === false ? "disabled" : ""}><span>${escapeHTML(o.store)}<small>${escapeHTML(o.title)}</small></span></label><strong>${currency(o.price)}</strong><span class="muted">${o.in_stock === false ? "Out of stock" : { match: "Likely match", review: "Check details", reject: "Different product" }[state.review?.offers[i]?.model_decision] || "Check details"}${state.review?.offers[i]?.reason ? ": " + escapeHTML(state.review.offers[i].reason) : ""}</span>${o.url && !window.SHELFSIGNAL_DEMO ? `<button type="button" class="quiet" data-action="track" data-index="${i}">Track this link</button>` : ""}</div>`).join("")}</div>
  <div class="flow-actions"><button type="button" class="quiet" data-action="back">Back</button><button type="submit" class="primary">Show suggested price</button></div></form>
  ${
    advice
      ? `<section class="flow-card result" aria-live="polite"><p>${{ raise: "Raise", lower: "Lower", hold: "Keep", review: "Review" }[advice.action]} · Suggested price</p><h2>${currency(advice.suggested_price)}</h2><p>${escapeHTML(resultReason(advice))}</p><div class="flow-grid"><span>My price <strong>${currency(p.price)}</strong></span><span>Middle store price <strong>${currency(advice.market_price)}</strong></span><span>Change <strong>${advice.suggested_price == null ? "—" : (((advice.suggested_price - p.price) / p.price) * 100).toFixed(1) + "%"}</strong></span><span>Estimated margin <strong>${advice.projected_margin == null ? "—" : advice.projected_margin.toFixed(1) + "%"}</strong></span><span>Estimated profit <strong>${currency(advice.estimated_profit)}</strong></span><span>Stores used <strong>${advice.used_ids.length}</strong></span></div>${
          Object.entries(advice.exclusions).length
            ? `<p>Left out: ${Object.entries(advice.exclusions)
                .map(
                  ([id, reason]) =>
                    `${escapeHTML(state.offers[Number(id)]?.store || "Offer")}: ${escapeHTML(reason)}`,
                )
                .join("; ")}</p>`
            : ""
        }<button type="button" class="quiet" data-action="save">Save product locally</button></section>`
      : ""
  }</section>`;
}
function savedView() {
  const row = (item) =>
    `<div class="offer-line"><span>${escapeHTML(item.data.title)}<small>Saved ${new Date(item.updated * 1000).toLocaleString()}</small></span><button class="quiet" data-action="edit-saved" data-id="${item.id}">Edit</button><button class="quiet" data-action="delete-saved" data-id="${item.id}">Delete</button></div>`;
  return `<section class="seller-flow"><div class="flow-head"><a href="#check" class="quiet">← Check my price</a><h1>My products</h1></div><div class="flow-card">${state.saved.length ? state.saved.map(row).join("") : "No saved products yet."}</div><div class="flow-card"><h2>Action list</h2>${state.actions.length ? state.actions.map((x) => `<p>${escapeHTML(x.title)} · ${escapeHTML(x.message)} · ${escapeHTML(x.basis)} · ${x.last_checked ? "Last checked " + new Date(x.last_checked * 1000).toLocaleString() : "Saved " + new Date(x.saved_at * 1000).toLocaleString()}</p>`).join("") : "No products to check yet."}</div>${window.SHELFSIGNAL_DEMO ? "" : `<div class="flow-card"><h2>Tracked links</h2>${state.watches.length ? state.watches.map((x) => `<div class="offer-line"><span>${escapeHTML(x.url)}<small>${x.error ? "Check failed · " : ""}${x.active ? "Active" : "Paused"} · Last checked ${x.latest ? new Date(x.latest.timestamp * 1000).toLocaleString() : "unknown"}</small></span><button class="quiet" data-action="watch-pause" data-id="${x.id}" data-active="${!!x.active}">${x.active ? "Pause" : "Resume"}</button><button class="quiet" data-action="watch-remove" data-id="${x.id}">Remove</button></div>`).join("") : "No tracked links yet."}</div>`}</section>`;
}

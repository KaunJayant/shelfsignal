const $ = (selector) => document.querySelector(selector);
const state = {
  step: 0,
  sample: false,
  product: { title: "", price: "", cost: "", currency: "USD" },
  offers: [],
  margin: 25,
  max_change: 10,
  fee: 0,
  shipping: 0,
  gst: 0,
  review: null,
  result: null,
  saved: [],
  actions: [],
  watches: [],
  savedId: null,
};
function resetSeller() {
  Object.assign(state, {
    step: 0,
    sample: false,
    product: { title: "", price: "", cost: "", currency: "USD" },
    offers: [],
    margin: 25,
    max_change: 10,
    fee: 0,
    shipping: 0,
    gst: 0,
    review: null,
    result: null,
    savedId: null,
  });
}
const escapeHTML = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const currency = (value) =>
  value == null
    ? "—"
    : new Intl.NumberFormat(
        state.product.currency === "INR" ? "en-IN" : "en-US",
        { style: "currency", currency: state.product.currency },
      ).format(value);
async function request(path, body) {
  const response = await fetch("/api/seller/" + path, {
    method: body ? "POST" : "GET",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const result = await response.json();
  if (!response.ok)
    throw Error(
      typeof result.detail === "string"
        ? result.detail
        : "Check your input and try again.",
    );
  return result;
}
function message(error) {
  $("#message").textContent = error.message || String(error);
}
function show() {
  const page =
    location.hash === "#check"
      ? "check"
      : location.hash === "#saved"
        ? "saved"
        : "home";
  document.body.dataset.view = page;
  $("#message").textContent = "";
  $("#main").innerHTML =
    page === "home"
      ? `<section class="intro"><div class="kicker">Product price intelligence</div><h1>Know the market.<br>Price with clarity.</h1><p>See what other stores charge for the same item and get a price that protects your margin.</p><div class="actions"><a href="#check">Check my price</a><a href="#check" id="sample">Try a sample</a></div></section>`
      : page === "saved"
        ? savedView()
        : flowView();
  if (page === "saved") loadSaved();
}
async function loadSaved() {
  try {
    if (window.SHELFSIGNAL_DEMO) {
      state.saved = JSON.parse(localStorage.getItem("shelfsignal-products") || "[]");
      state.actions = state.saved.map((item) => ({ title: item.data.title, message: "Review your saved offers", basis: "based on saved prices", saved_at: item.updated }));
      state.watches = [];
      if (location.hash === "#saved") $("#main").innerHTML = savedView();
      return;
    }
    const [saved, actions, response] = await Promise.all([
      request("products"),
      request("actions"),
      fetch("/api/watch"),
    ]);
    state.saved = saved;
    state.actions = actions;
    state.watches = await response.json();
    if (location.hash === "#saved") $("#main").innerHTML = savedView();
  } catch (error) {
    message(error);
  }
}
document.addEventListener("click", async (event) => {
  if (event.target.closest("#sample")) {
    event.preventDefault();
    try {
      resetSeller();
      const sample = await request("sample");
      state.product = {
        title: sample.title,
        price: sample.price,
        cost: sample.cost,
        currency: sample.currency,
      };
      state.offers = sample.offers.map((offer) => ({
        ...offer,
        confirmed: false,
      }));
      state.sample = true;
      state.step = 1;
      location.hash = "check";
      show();
    } catch (error) {
      message(error);
    }
  }
  if (event.target.closest('.intro a[href="#check"]:not(#sample)')) {
    resetSeller();
  }
  const button = event.target.closest("[data-action]");
  if (!button) return;
  try {
    if (button.dataset.action === "next") {
      state.review = await request("analyze", {
        ...state.product,
        offers: state.offers,
        margin: state.margin,
        max_change: state.max_change,
        fee: state.fee,
        shipping: state.shipping,
        gst: state.gst,
      });
      state.step = 2;
      show();
    }
    if (button.dataset.action === "tick-likely") {
      state.offers.forEach((offer, index) => {
        if (
          offer.in_stock === true &&
          state.review?.offers[index]?.model_decision === "match"
        )
          offer.confirmed = true;
      });
      state.result = null;
      show();
    }
    if (button.dataset.action === "save") {
      const data = {
        ...state.product,
        offers: state.offers,
        margin: state.margin,
        max_change: state.max_change,
        fee: state.fee,
        shipping: state.shipping,
        gst: state.gst,
      };
      if (window.SHELFSIGNAL_DEMO) {
        const rows = JSON.parse(localStorage.getItem("shelfsignal-products") || "[]");
        const id = state.savedId || Date.now();
        const updated = Math.floor(Date.now() / 1000);
        const next = rows.filter((item) => item.id !== id);
        next.push({id, data, updated});
        localStorage.setItem("shelfsignal-products", JSON.stringify(next));
        state.savedId = id;
        $("#message").textContent = "Product saved in this browser.";
      } else {
      const url = state.savedId ? `products/${state.savedId}` : "products";
      const response = await fetch("/api/seller/" + url, {
        method: state.savedId ? "PUT" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ data }),
      });
      if (!response.ok) throw Error("Could not save product.");
      state.savedId = (await response.json()).id;
      $("#message").textContent = "Product saved locally.";
      }
    }
    if (button.dataset.action === "edit-saved") {
      const saved = state.saved.find((x) => x.id === Number(button.dataset.id));
      state.product = {
        title: saved.data.title,
        price: saved.data.price,
        cost: saved.data.cost,
        currency: saved.data.currency,
      };
      state.offers = saved.data.offers || [];
      state.margin = saved.data.margin ?? 25;
      state.max_change = saved.data.max_change ?? 10;
      state.fee = saved.data.fee ?? 0;
      state.shipping = saved.data.shipping ?? 0;
      state.gst = saved.data.gst ?? 0;
      state.savedId = saved.id;
      state.step = 0;
      location.hash = "check";
      show();
    }
    if (button.dataset.action === "delete-saved") {
      if (window.SHELFSIGNAL_DEMO) {
        const rows = JSON.parse(localStorage.getItem("shelfsignal-products") || "[]");
        localStorage.setItem("shelfsignal-products", JSON.stringify(rows.filter((item) => item.id !== Number(button.dataset.id))));
        loadSaved();
      } else {
      const response = await fetch(
        "/api/seller/products/" + button.dataset.id,
        { method: "DELETE" },
      );
      if (!response.ok) throw Error("Could not delete product.");
      loadSaved();
      }
    }
    if (
      button.dataset.action === "watch-pause" ||
      button.dataset.action === "watch-remove"
    ) {
      const action =
        button.dataset.action === "watch-remove"
          ? "remove"
          : button.dataset.active === "true"
            ? "pause"
            : "resume";
      const response = await fetch(
        `/api/watch/${button.dataset.id}/${action}`,
        { method: "POST" },
      );
      if (!response.ok) throw Error("Could not update tracked link.");
      loadSaved();
    }
    if (button.dataset.action === "back") {
      state.step--;
      state.result = null;
      show();
    }
    if (button.dataset.action === "remove") {
      state.offers.splice(Number(button.dataset.index), 1);
      show();
    }
    if (button.dataset.action === "track") {
      const offer = state.offers[Number(button.dataset.index)];
      const response = await fetch("/api/watch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: offer.url, hours: 24 }),
      });
      const body = await response.json();
      if (!response.ok)
        throw Error(
          typeof body.detail === "string"
            ? body.detail
            : "Could not track link.",
        );
      $("#message").textContent =
        "Tracking this link daily while ShelfSignal is running.";
      button.disabled = true;
    }
    if (button.dataset.action === "confirm") {
      state.offers[Number(button.dataset.index)].confirmed = button.checked;
      state.result = null;
    }
  } catch (error) {
    message(error);
  }
});
document.addEventListener("change", (event) => {
  if (event.target.matches("[data-confirm]")) {
    state.offers[Number(event.target.dataset.confirm)].confirmed =
      event.target.checked;
    state.result = null;
    $(".result")?.remove();
  }
});
document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (
    !form.matches(
      "#product-form,#offer-form,#manual-form,#csv-form,#confirm-form",
    )
  )
    return;
  event.preventDefault();
  try {
    if (form.id === "product-form") {
      const fields = new FormData(form);
      state.product = {
        title: String(fields.get("title")).trim(),
        price: Number(fields.get("price")),
        cost: Number(fields.get("cost")),
        currency: String(fields.get("currency")),
      };
      state.margin = Number(fields.get("margin"));
      state.max_change = Number(fields.get("max_change"));
      state.fee = Number(fields.get("fee"));
      state.shipping = Number(fields.get("shipping"));
      state.gst = Number(fields.get("gst"));
      if (
        !state.product.title ||
        !(state.product.price > 0) ||
        state.product.cost < 0
      )
        throw Error("Enter your product name, price and cost.");
      state.step = 1;
      state.result = null;
    } else if (form.id === "offer-form") {
      const url = String(new FormData(form).get("url")).trim();
      const found = await request("link", { url });
      if (found.currency !== state.product.currency)
        throw Error("This link uses a different currency.");
      state.offers.push({ ...found, confirmed: false });
    } else if (form.id === "manual-form") {
      const values = new FormData(form);
      state.offers.push({
        store: String(values.get("store")).trim(),
        title: String(values.get("title")).trim(),
        price: Number(values.get("price")),
        in_stock: values.get("in_stock") === "true",
        confirmed: false,
      });
    } else if (form.id === "csv-form") {
      const file = form.querySelector("input[type=file]").files[0];
      if (file.size > 1000000) throw Error("Choose a CSV up to 1 MB.");
      const text = new TextDecoder("utf-8", { fatal: true }).decode(
        await file.arrayBuffer(),
      );
      const imported = await request("csv", {
        text,
        currency: state.product.currency,
      });
      state.offers.push(
        ...imported.offers.map((offer) => ({ ...offer, confirmed: false })),
      );
    } else if (form.id === "confirm-form") {
      state.result = await request("analyze", {
        ...state.product,
        offers: state.offers,
        margin: state.margin,
        max_change: state.max_change,
        fee: state.fee,
        shipping: state.shipping,
        gst: state.gst,
      });
    }
    show();
    if (form.id === "confirm-form")
      $(".result")?.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    message(error);
  }
});
window.addEventListener("hashchange", show);
show();

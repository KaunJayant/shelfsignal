const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
async function run() {
  const browser = await chromium.launch({
    channel: process.env.BROWSER || "msedge",
    headless: true,
  });
  try {
    const page = await browser.newPage({
      viewport: { width: 1280, height: 900 },
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL || "http://127.0.0.1:8765/");
    assert.equal(
      await page.locator(".intro h1").innerText(),
      "Know the market.\nPrice with clarity.",
    );
    assert.equal(await page.locator("header nav").count(), 0);
    await page.getByText("Try a sample").click();
    await page.getByText("Sample data").waitFor();
    assert.equal(await page.locator("#manual-form").count(), 1);
    await page.getByText("Back", { exact: true }).click();
    await page.getByText("Continue to offers").click();
    await page.getByText("Offers added (8)").waitFor();
    await page.getByText("Review matches").click();
    await page.locator("[data-confirm]").first().waitFor();
    assert.equal((await page.locator("[data-confirm]").count()) > 0, true);
    assert.equal(await page.locator("[data-confirm]:checked").count(), 0);
    assert.equal(await page.locator("[data-confirm]:disabled").count(), 1);
    await page.getByText("Show suggested price").click();
    assert.equal(await page.locator(".result h2").innerText(), "—");
    await page.getByText("Tick all likely matches").click();
    assert((await page.locator("[data-confirm]:checked").count()) >= 3);
    const checks = page.locator("[data-confirm]");
    for (let i = 0; i < (await checks.count()); i++)
      if ((await checks.nth(i).isEnabled()) && i < 5)
        await checks.nth(i).check();
    await page.getByText("Show suggested price").click();
    await page.waitForFunction(
      () => document.querySelector(".result h2")?.textContent !== "—",
    );
    await page.getByText("Save product locally").click();
    await page.getByText("Product saved locally.").waitFor();
    const firstCreatedId = await page.evaluate(() => state.savedId);
    await page.getByText("My products and tracked links").click();
    await page.getByText("Action list").waitFor();
    await page.getByText("based on saved prices").waitFor();
    assert((await page.locator(".seller-flow").innerText()).includes("$"));
    assert(
      !(await page.locator(".seller-flow").innerText()).includes(
        "Keep your price at 0.00",
      ),
    );
    await page.getByText("← Check my price").click();
    await page.getByText("← ShelfSignal").click();
    await page.getByText("Check my price", { exact: true }).click();
    assert.deepEqual(
      await page.evaluate(() => ({
        id: state.savedId,
        fee: state.fee,
        shipping: state.shipping,
        gst: state.gst,
        margin: state.margin,
        max: state.max_change,
        offers: state.offers.length,
        title: state.product.title,
      })),
      {
        id: null,
        fee: 0,
        shipping: 0,
        gst: 0,
        margin: 25,
        max: 10,
        offers: 0,
        title: "",
      },
    );
    await page.getByText("← ShelfSignal").click();
    await page.evaluate(() => {
      state.savedId = 999;
      state.fee = 9;
      state.shipping = 20;
      state.gst = 18;
      state.margin = 40;
      state.max_change = 3;
    });
    await page.getByText("Try a sample").click();
    assert.deepEqual(
      await page.evaluate(() => ({
        id: state.savedId,
        fee: state.fee,
        shipping: state.shipping,
        gst: state.gst,
        margin: state.margin,
        max: state.max_change,
      })),
      { id: null, fee: 0, shipping: 0, gst: 0, margin: 25, max: 10 },
    );
    await page.getByText("Review matches").click();
    await page.locator("[data-confirm]").first().waitFor();
    await page.getByText("Tick all likely matches").click();
    await page.getByText("Show suggested price").click();
    await page.locator(".result").waitFor();
    await page.getByText("Save product locally").click();
    await page.getByText("Product saved locally.").waitFor();
    const secondCreatedId = await page.evaluate(() => state.savedId);
    assert.notEqual(firstCreatedId, secondCreatedId);
    await page.getByText("My products and tracked links").click();
    await page
      .locator(`[data-action="delete-saved"][data-id="${firstCreatedId}"]`)
      .waitFor();
    await page
      .locator(`[data-action="delete-saved"][data-id="${secondCreatedId}"]`)
      .waitFor();
    for (const id of [firstCreatedId, secondCreatedId]) {
      const response = await page.evaluate(
        (createdId) =>
          fetch(`/api/seller/products/${createdId}`, { method: "DELETE" }).then(
            (r) => r.ok,
          ),
        id,
      );
      assert(response);
    }
    await page.getByText("← Check my price").click();
    await page.getByText("← ShelfSignal").click();
    await page.getByText("Check my price", { exact: true }).click();
    await page.locator('[name="title"]').fill("Headphones X");
    await page.locator('[name="price"]').fill("1000");
    await page.locator('[name="cost"]').fill("1105");
    await page.getByText("Continue to offers").click();
    await page.getByText("Enter an offer yourself").click();
    await page.locator('#manual-form [name="store"]').fill("Shop");
    await page.locator('#manual-form [name="title"]').fill("Headphones X");
    await page.locator('#manual-form [name="price"]').fill("990");
    await page.locator("#manual-form button").click();
    await page.getByText("Review matches").click();
    await page.locator("[data-confirm]").first().waitFor();
    await page.getByText("Show suggested price").click();
    await page.getByText(/Your minimum price is/).waitFor();
    assert(
      (await page.locator(".result").innerText()).includes("10% change limit"),
    );
    assert.deepEqual(errors, []);
    console.log(
      "Seller browser flow passed: sample, review gate, confirmed pricing, save and delete",
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});

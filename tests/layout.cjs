const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
async function run() {
  const browser = await chromium.launch({
    channel: process.env.BROWSER || "msedge",
    headless: true,
  });
  try {
    const page = await browser.newPage();
    for (const width of [375, 1280]) {
      await page.setViewportSize({ width, height: 850 });
      await page.goto(process.env.BASE_URL || "http://127.0.0.1:8765/");
      await page.locator(".intro h1").waitFor();
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        "Home overflow at " + width,
      );
      await page.getByText("Check my price").click();
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        "Step 1 overflow at " + width,
      );
      await page.locator("[name=title]").fill("Sony WH-1000XM5");
      await page.locator("[name=price]").fill("350");
      await page.locator("[name=cost]").fill("200");
      await page.getByText("Continue to offers").click();
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        "Step 2 overflow at " + width,
      );
      await page.getByText("Enter an offer yourself").click();
      await page.locator("#manual-form [name=store]").fill("Shop");
      await page.locator("#manual-form [name=title]").fill("Sony WH-1000XM5");
      await page.locator("#manual-form [name=price]").fill("300");
      await page.locator("#manual-form button").click();
      await page.getByText("Review matches").click();
      await page.locator("[data-confirm]").first().waitFor();
      assert.equal(
        await page
          .locator("#signal")
          .evaluate((el) => getComputedStyle(el).display),
        width === 375 ? "none" : "block",
      );
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        "Step 3 overflow at " + width,
      );
      assert.equal(await page.locator("[data-confirm]").count(), 1);
      await page.getByText("Show suggested price").click();
      await page.locator(".result").waitFor();
      const spacing = await page.evaluate(() => {
        const card = document
          .querySelector("#confirm-form .flow-card")
          .getBoundingClientRect();
        const actions = document
          .querySelector("#confirm-form > .flow-actions")
          .getBoundingClientRect();
        const result = document
          .querySelector(".result")
          .getBoundingClientRect();
        return [actions.top - card.bottom, result.top - actions.bottom];
      });
      assert(
        spacing.every((gap) => gap >= 23),
        `Spacing at ${width}px: ${spacing}`,
      );
      await page.getByText("My products and tracked links").click();
      await page.getByText("Action list").waitFor();
      if (width === 1280) {
        await page.emulateMedia({ reducedMotion: "reduce" });
        const points = await page.locator("#signal").evaluate((canvas) => {
          const { width, height } = canvas;
          const pixels = canvas.getContext("2d").getImageData(0, 0, width, height).data;
          let count = 0;
          for (let y = 20; y < height - 20; y += 2)
            for (let x = 55; x < 220; x += 2)
              if (pixels[(y * width + x) * 4] > 12) count++;
          return count;
        });
        assert(points > 100, `Reduced-motion helix has only ${points} visible points`);
      }
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        "Saved products overflow at " + width,
      );
      console.log("Layout passed at " + width + "px");
    }
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});

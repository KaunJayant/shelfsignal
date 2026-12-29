# ShelfSignal

ShelfSignal helps a small online seller answer “Should I change my price?” Enter your product name, selling price, cost and currency. Add other stores' offers by public product link, manual entry or CSV. Confirm matching items, then see an advisory price and a short reason. Offers that have not been confirmed are excluded from the calculation.

## Start

Use Python 3.13.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:8765/. “Check my price” starts with empty fields. “Try a sample” loads the bundled example and labels it as sample data.

1. Enter your product details. Set minimum margin and maximum price change under **Pricing rules** if the defaults of 25% and 10% do not fit.
2. Add offers. A link works when a public HTTPS product page exposes supported structured data or metadata. Manual entry accepts a store, item name and price. CSV import uses `store,offer_title,offer_price,in_stock,currency`, UTF-8, up to 1 MB. All prices must use the selected currency.
3. Confirm offers that are the same product. Leave different products unconfirmed. Select **Show suggested price**. At least three distinct in-stock stores are needed for a recommendation. “Track this link” stores a linked offer for daily checks while the local server is running.

“Tick all likely matches” is optional. It selects only in-stock offers marked likely by Web Link. Check the item names and variants yourself. Use **Back** to change inputs without losing offers. The result shows the price direction, change, estimated margin, stores used, and exclusions.

Under **Pricing rules and costs**, optional marketplace fee, shipping and GST change the estimate. The selling price includes GST and the entered product cost excludes GST. Estimated profit is `P - P*g/(100+g) - P*fee/100 - shipping - cost`. Margin is estimated profit divided by `P`. These inputs affect the minimum price and recommendation.

Open **My products and tracked links** from the pricing flow to save, edit or delete local products. The action list uses current, successful tracked-link observations when at least three are available. Otherwise it labels estimates **based on saved prices** and shows when those prices were saved. It gives a reason when no price can be suggested. Tracked links can be paused, resumed or removed there. Data stays in local SQLite files in `.local/`.

![Landing page](docs/landing.png)
![Add competitor offers](docs/form.png)
![Price result](docs/result.png)

Web Link scores every submitted pair. A model score alone never includes an offer in the recommendation. The app does not change prices on a storefront. Your product and offer inputs are held while the page stays open. Tracked links persist in `.local/watch.db`.

## Public demo on Render

The included `render.yaml` defines a free web service with Python 3.13.5 and `PUBLIC_DEMO=1`. Connect the repository to Render and create a Blueprint from `render.yaml`. The service starts with `python app.py` and listens on Render's `PORT`.

In demo mode, saved products stay in the visitor's browser using localStorage. Link import and tracking are disabled, and server-side product storage is unavailable. A visitor who clears browser data loses their saved products. The demo accepts up to 50 offers and CSV files up to 100 KB. Local mode remains the default and supports tracking in SQLite.

## Verification

```sh
python -m pip install -r requirements-dev.txt
python -m unittest -v
python -m tests.replay
node tests/browser.cjs
node tests/layout.cjs
node tests/demo-browser.cjs
```

The browser checks require Playwright Core and Edge. Run the standard checks against the local server. The demo browser check expects `PUBLIC_DEMO=1` on port 8878. Model reports and reproduction details remain in `docs/experiments.md` and `matcher/`. Historical forecast experiments remain in `docs/forecast.md`. They are outside the seller interface.

## License and model notes

ShelfSignal is provided under the [MIT license](LICENSE). Font licenses are in `web/fonts/`. The [model documentation](matcher/README.md) and [experiments](docs/experiments.md) describe data sources and evaluation.

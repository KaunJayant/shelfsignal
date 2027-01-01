# ShelfSignal

ShelfSignal helps small online sellers compare prices for the same product and see a suggested price that respects their costs and pricing rules.

## [Try the live demo](https://shelfsignal-tesi.onrender.com/)

Choose **Try a sample** to explore the full flow without uploading data. Review the suggested matches, select **Tick all likely matches**, then choose **Show suggested price**. The sample should suggest **$317.00**. The first visit can take a minute while the free service wakes up.

The live demo uses fictional sample offers. You can also enter offers manually or import a CSV. Saved products stay in your browser. Link import and tracking are available in the local version.

![ShelfSignal live landing page](docs/landing.png)

## How it works

1. **Enter your product.** Add your current price, cost and currency. Under Pricing rules and costs, set your minimum margin, maximum change, marketplace fee, shipping and GST.
2. **Add competitor offers.** Enter offers manually or import a CSV. The local version can also fetch supported public product links.
3. **Confirm matches.** ShelfSignal scores product titles with its Web Link model. Only offers you confirm can affect the result. It then shows a suggested price, estimated margin, estimated profit and any excluded offers.

The result is advisory. ShelfSignal does not change your storefront prices. At least three distinct in-stock stores are required for a suggestion.

![Offers in the live demo](docs/form.png)

![Confirmed matches and the sample price result](docs/result.png)

## Pricing estimate

Selling price includes GST and product cost excludes GST. Estimated profit is:

```text
price - price × GST / (100 + GST) - price × fee / 100 - shipping - cost
```

Estimated margin is profit divided by price. The minimum price accounts for these inputs and your chosen margin.

## Run locally

Requires Python 3.13.

```sh
python -m pip install -r requirements.txt
python app.py
```

Open [localhost:8765](http://127.0.0.1:8765/) on the same computer. Local mode supports product-link import and tracking for supported public HTTPS pages. The scheduler checks tracked links while the app is running. Products and tracking data are stored in local SQLite files.

For CSV import, use UTF-8 columns `store,offer_title,offer_price,in_stock,currency`. All offers in a comparison must use the chosen currency. The live demo accepts up to 50 offers and a 100 KB CSV.

## Public demo configuration

`render.yaml` configures a free Render service with `PUBLIC_DEMO=1`. In this mode, product saves use browser localStorage, tracking and link fetching are disabled, and server-side product storage is blocked. Clearing browser data removes saved demo products.

## Tests and model documentation

```sh
python -m pip install -r requirements-dev.txt
python -m unittest -v
python -m tests.replay
```

The browser checks are `tests/browser.cjs`, `tests/layout.cjs` and `tests/demo-browser.cjs`. They require Playwright Core, Edge and a running server. The demo browser check expects public-demo mode on port 8878.

See [model documentation](matcher/README.md) and [evaluation details](docs/experiments.md) for the methods, measured results and limitations. The project uses the [MIT license](LICENSE); font licenses are in `web/fonts/`.

# Forecasting the next observed price

Use a single product, store and currency. Each input row carries an integer Unix timestamp in seconds and a positive price. Simultaneous observations collapse to their median before scoring. Ten distinct timestamps are required to produce a forecast.

## How the backtest works

The target is the price recorded at the next observation. At each origin, ShelfSignal sees only the preceding rows. It estimates the horizon from the median gap between the latest seven observations. Missing dates stay missing. A surprise delay counts against the forecast.

Three candidates use the latest seven observations, or all available rows during warmup.

- **Persistence** repeats the last price.
- **Median** uses the median quote to dampen short-lived promotions.
- **Trend** estimates the median pairwise slope in price per second. It projects each point forward to the estimated next timestamp and takes the median projection. A projection below one cent falls back to the last price.

Starting with five observations, each candidate predicts the next price. The first two errors initialize the selector. At every later step a challenger must reduce mean absolute error (MAE) by more than 5% versus persistence on up to 12 **previously scored** observations. Otherwise persistence wins. This 5% hurdle is a policy choice.

The reported MAE averages the selected forecasts over the final `count - 7` observations. Baseline MAE covers the same observations using persistence throughout. Both metrics are in the price currency. The selected method can change between observations, and its backtest can lose to persistence. Small samples deserve caution.

## Reproduce a synthetic check

Run from the project root.

```python
from forecast import forecast

fixtures = {
    "Flat": [100] * 20,
    "Rising with gaps": list(range(100, 120)),
    "Reversal": list(range(100, 112)) + list(range(111, 99, -1)),
}
for name, prices in fixtures.items():
    rows = [
        {"timestamp": 1_700_000_000 + day * 86_400, "price": price}
        for day, price in enumerate(prices)
        if name != "Rising with gaps" or day not in (5, 13)
    ]
    result = forecast(rows)
    print(name, result["evaluation_count"], result["mae"], result["baseline_mae"])
```

| Synthetic series | Scored forecasts | Adaptive MAE | Persistence MAE |
| --- | ---: | ---: | ---: |
| Flat | 13 | 0.0000 | 0.0000 |
| Rising with gaps | 11 | 0.0909 | 1.0909 |
| Reversal | 17 | 1.0765 | 0.9412 |

The reversal exposes the cost of switching methods after a change in direction. These fixtures check implementation behavior. Real forecasting performance depends on the observed history and collection schedule.

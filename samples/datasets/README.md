# Sample datasets

The CSV files here are not committed. Recreate them with:

```bash
python ml/data/download_datasets.py
```

| File | Source | Licence | Rows × cols | Used for |
|---|---|---|---|---|
| `bank_marketing.csv` | UCI Bank Marketing, `bank-additional-full.csv`. Moro, Rita & Cortez (2014), https://doi.org/10.24432/C5K306. `duration` dropped (only known after the call: target leakage) | CC BY 4.0 | 41,188 × 20 | classification (`y`, positive `yes`) |
| `california_housing.csv` | StatLib California Housing via `sklearn.datasets.fetch_california_housing`. Pace & Barry (1997). Target renamed `median_house_value_100k` | public domain | 20,640 × 9 | regression |
| `retail_customers_rfm.csv` | UCI Online Retail II. Chen (2012), https://doi.org/10.24432/C5CG6D. Aggregated per customer: recency, frequency, monetary value, average order value, country | CC BY 4.0 | 5,878 × 6 | clustering |

None of these contain personal names or contact details. The retail data identifies customers only by a numeric
id from the original dataset.

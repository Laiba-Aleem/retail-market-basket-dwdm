# Market Basket Analysis for Retail Transactions

Data Warehouse and Data Mining course project. The project loads retail transactions into a star-schema warehouse (PostgreSQL) and then mines products that are bought together (Apriori / FP-Growth).

## Dataset

UCI **Online Retail** (the original dataset, not Online Retail II): 541,909 online transactions with InvoiceNo, StockCode, Description, Quantity, InvoiceDate, UnitPrice, CustomerID and Country.

The dataset is not stored in this repository. Download `Online Retail.xlsx` from the UCI Machine Learning Repository and place it in the `data/` folder (this folder is listed in `.gitignore`).

## Repository structure

```
data/         dataset (not committed)
sql/          01_create_tables.sql  (star schema DDL)
etl/          etl.py                (extract, clean, load, validate)
notebooks/    profiling and association-rule mining notebooks
docs/         requirements, schema diagram, data dictionary, ETL summary, report
```

## Warehouse design

Star schema: `fact_sales` (grain: one product line on one invoice) linked to `dim_date`, `dim_product`, `dim_customer` and `dim_country`. See `docs/schema.png` and `docs/02_data_dictionary.docx`.

## How to run

1. Install PostgreSQL and create an empty database named `retail_dw`.
2. Run `sql/01_create_tables.sql` in that database (for example in pgAdmin's Query Tool).
3. Install the Python libraries:
   ```
   pip install pandas openpyxl sqlalchemy psycopg2-binary
   ```
4. Put `Online Retail.xlsx` in `data/`, then from the repository root run:
   ```
   python etl/etl.py
   ```
   The script asks for the PostgreSQL password (user `postgres`, host `localhost`, port 5432). It can be re-run safely: it clears the tables before loading.
5. After loading, the cleaning and reconciliation summary is saved in `docs/etl_summary.txt`.

## ETL result

541,909 source rows, 519,743 rows loaded into `fact_sales` after cleaning (duplicates, cancelled invoices and their original orders, invalid quantities and prices, and non-product codes such as postage and vouchers). Customer IDs are stored as salted hashes. Rows without a CustomerID are kept and linked to an `UNKNOWN` customer. Full detail and reasons are in the report and `docs/etl_summary.txt`.

## Limitations

- Online sales only (no store or promotion data), so conclusions should not be applied to physical stores.
- The dataset has no changing customer attributes, so a Type 2 slowly changing dimension was not implemented (documented in the report).
- Cancellations without a CustomerID cannot be matched to their original orders.

## Team

Laiba Aleem and Shifa Rizwan.

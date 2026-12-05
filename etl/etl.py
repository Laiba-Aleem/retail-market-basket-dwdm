import hashlib
from getpass import getpass
from urllib.parse import quote_plus

import pandas as pd
from sqlalchemy import create_engine, text

SRC = "data/Online Retail.xlsx"
SALT = "dwdm-retail-2026"

# Codes jo asli product nahi hain (dak, fees, vouchers, manual/adjustment entries)
NON_PRODUCT_CODES = ["POST", "DOT", "C2", "BANK CHARGES", "AMAZONFEE", "M", "B", "S"]


def find_cancelled_originals(df):
    """Har cancel row (InvoiceNo 'C...') ke liye uska asli order dhoondo:
    same customer, same product, same quantity, aur cancel se pehle ka.
    Un asli rows ke index wapas karta hai."""
    is_cancel = df["InvoiceNo"].str.startswith("C")
    known = df["CustomerID"].notna()
    c = df[is_cancel & known & (df["Quantity"] < 0)].copy()
    o = df[~is_cancel & known & (df["Quantity"] > 0)].copy()
    c["match_qty"] = -c["Quantity"]
    o["match_qty"] = o["Quantity"]
    keys = ["CustomerID", "StockCode", "match_qty"]
    c = c.sort_values("InvoiceDate")
    o = o.sort_values("InvoiceDate")
    c["n"] = c.groupby(keys).cumcount()
    o["n"] = o.groupby(keys).cumcount()
    pairs = o.reset_index().merge(c, on=keys + ["n"], suffixes=("_o", "_c"))
    pairs = pairs[pairs["InvoiceDate_o"] <= pairs["InvoiceDate_c"]]
    return pairs["index"].tolist()


def clean(df, note):
    note("Source rows", len(df))

    df["StockCode"] = df["StockCode"].str.strip().str.upper()
    df["Description"] = df["Description"].str.strip().str.upper()
    df["Country"] = df["Country"].str.strip()

    n = len(df); df = df.drop_duplicates()
    note("Removed exact duplicate rows", n - len(df))

    n = len(df); df = df.dropna(subset=["StockCode", "Description"])
    note("Removed rows with missing product code/description", n - len(df))

    # cancel rows hatane se PEHLE unke asli orders dhoondo
    originals = find_cancelled_originals(df)
    n = len(df); df = df.drop(index=originals)
    note("Removed original orders that were later cancelled (matched)", n - len(df))

    n = len(df); df = df[~df["InvoiceNo"].str.startswith("C")]
    note("Removed cancelled invoices (start with C)", n - len(df))

    n = len(df); df = df[(df["Quantity"] > 0) & (df["UnitPrice"] > 0)]
    note("Removed rows with quantity <= 0 or price <= 0", n - len(df))

    n = len(df)
    non_product = df["StockCode"].isin(NON_PRODUCT_CODES) | df["StockCode"].str.startswith("GIFT_")
    df = df[~non_product]
    note("Removed non-product codes (postage, fees, vouchers, manual)", n - len(df))

    df = df.copy()
    df["revenue"] = (df["Quantity"] * df["UnitPrice"]).round(2)
    df["customer_hash"] = df["CustomerID"].apply(
        lambda x: "UNKNOWN" if pd.isna(x)
        else hashlib.sha256(f"{SALT}-{int(x)}".encode()).hexdigest())
    note("Rows kept after cleaning", len(df))
    note("Rows with unknown customer (kept)", int((df["customer_hash"] == "UNKNOWN").sum()))
    return df


def main():
    # password script mein likhna nahi, yahan poochha jayega (GitHub par na jaye)
    pwd = getpass("PostgreSQL password: ")
    engine = create_engine(f"postgresql+psycopg2://postgres:{quote_plus(pwd)}@localhost:5432/retail_dw")

    log = []
    def note(msg, n):
        log.append(f"{msg}: {n}")
        print(f"{msg}: {n}")

    # ---------- 1. EXTRACT ----------
    df = pd.read_excel(SRC, dtype={"InvoiceNo": str, "StockCode": str})

    # ---------- 2. TRANSFORM ----------
    df = clean(df, note)

    dim_product = (df.groupby("StockCode")["Description"]
                     .agg(lambda s: s.mode().iloc[0]).reset_index()
                     .rename(columns={"StockCode": "stock_code", "Description": "description"}))
    dim_customer = pd.DataFrame({"customer_hash": df["customer_hash"].unique()})
    dim_country = pd.DataFrame({"country_name": df["Country"].unique()})

    dates = pd.to_datetime(df["InvoiceDate"]).dt.normalize().drop_duplicates().sort_values()
    dim_date = pd.DataFrame({"full_date": dates})
    dim_date["date_key"] = dim_date["full_date"].dt.strftime("%Y%m%d").astype(int)
    dim_date["year"] = dim_date["full_date"].dt.year
    dim_date["quarter"] = dim_date["full_date"].dt.quarter
    dim_date["month"] = dim_date["full_date"].dt.month
    dim_date["month_name"] = dim_date["full_date"].dt.month_name()
    dim_date["day"] = dim_date["full_date"].dt.day
    dim_date["day_name"] = dim_date["full_date"].dt.day_name()
    dim_date["full_date"] = dim_date["full_date"].dt.date

    # ---------- 3. LOAD ----------
    with engine.begin() as conn:   # dobara chalane par purana data saaf (reproducible)
        conn.execute(text("TRUNCATE fact_sales, dim_date, dim_product, dim_customer, dim_country RESTART IDENTITY CASCADE"))

    dim_date.to_sql("dim_date", engine, if_exists="append", index=False)
    dim_product.to_sql("dim_product", engine, if_exists="append", index=False)
    dim_customer.to_sql("dim_customer", engine, if_exists="append", index=False)
    dim_country.to_sql("dim_country", engine, if_exists="append", index=False)

    prod_map = pd.read_sql("SELECT product_key, stock_code FROM dim_product", engine)
    cust_map = pd.read_sql("SELECT customer_key, customer_hash FROM dim_customer", engine)
    ctry_map = pd.read_sql("SELECT country_key, country_name FROM dim_country", engine)

    fact = (df.merge(prod_map, left_on="StockCode", right_on="stock_code")
              .merge(cust_map, on="customer_hash")
              .merge(ctry_map, left_on="Country", right_on="country_name"))
    assert len(fact) == len(df), "Kuch rows keys ke saath match nahi hui!"

    fact["date_key"] = pd.to_datetime(fact["InvoiceDate"]).dt.strftime("%Y%m%d").astype(int)
    fact = fact.rename(columns={"InvoiceNo": "invoice_no", "Quantity": "quantity", "UnitPrice": "unit_price"})
    fact = fact[["invoice_no", "date_key", "product_key", "customer_key", "country_key",
                 "quantity", "unit_price", "revenue"]]
    fact.to_sql("fact_sales", engine, if_exists="append", index=False, chunksize=5000, method="multi")

    # ---------- 4. VALIDATE ----------
    with engine.connect() as c:
        cnt, rev = c.execute(text("SELECT COUNT(*), SUM(revenue) FROM fact_sales")).one()
    note("Rows loaded in fact_sales", cnt)
    note("Total revenue in fact_sales", rev)
    note("Total revenue in cleaned data", round(df["revenue"].sum(), 2))
    note("Counts match", cnt == len(df))
    for t in ["dim_date", "dim_product", "dim_customer", "dim_country"]:
        with engine.connect() as c:
            note(f"Rows in {t}", c.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar())

    with open("docs/etl_summary.txt", "w") as f:
        f.write("\n".join(log))
    print("Done. Summary saved to docs/etl_summary.txt")


if __name__ == "__main__":
    main()

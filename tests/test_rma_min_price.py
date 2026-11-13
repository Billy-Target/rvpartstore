"""Black-box tests for the RMA sales floor on the Shopify side
(RMA_MIN_PRICE_DESIGN.md, Rev 1 item 3):
  - sources.load_rma_min_prices(db): any error / 0 rows -> empty ['upc','min_price'] frame, never raises
  - pricing.compute_changes(..., min_price_df=None):
      UPC path: only rows whose lowest_vendor == 'IB' get new_price = max(new_price, floor)
      RMA-only path: new_price = max(new_price, floor)
      when a floor raised the price, compareAtPrice = max(compareAtPrice, new_price)
      match on int(upc) (leading zeros irrelevant); non-digit floor UPCs are ignored
  - main passes the loaded frame to compute_changes.
"""
import types

import pandas
import pytest

import main as main_mod
from rvpartstore import sources
from rvpartstore.pricing import compute_changes

from .conftest import (
    make_feed_row, make_feed_df, make_store_row, make_store_df,
    empty_amazon_df, make_amazon_df, empty_rma_sheet_df, make_rma_sheet_df,
    empty_restricted_df, empty_map_df, empty_upc_exception_df, make_pricing_settings,
)

UPC = "012345678943"


def _floors(rows):
    return pandas.DataFrame(rows, columns=["upc", "min_price"])


def _run(store_rows, feed_rows, amazon_df, rma_df=None, **kwargs):
    return compute_changes(
        make_store_df(store_rows), make_feed_df(feed_rows), amazon_df,
        rma_df if rma_df is not None else empty_rma_sheet_df(),
        empty_restricted_df(), empty_map_df(), empty_upc_exception_df(),
        make_pricing_settings(), **kwargs,
    )


def _price(cs, vid):
    m = cs.prices.loc[cs.prices["variantId"] == vid]
    assert len(m.index) == 1
    return m.iloc[0]


# --- UPC path, IB is lowest vendor (RMA stock sold first; amazon IB price 200) ---------------
def _ib_case(**kwargs):
    feed = [make_feed_row(UPC, keystoneCost=5.0, keystoneQuantity=10)]
    amazon = make_amazon_df([{"price": 200.0, "quantity": 5, "seller-sku": "XX-IB-" + UPC, "status": "Active"}])
    rma = make_rma_sheet_df([{"UPC": UPC, "quantity on hand": "3", "Cost CAD @": 50.0}])
    store = [make_store_row("P5", "V5", UPC, price=1.00, quantity=0)]
    return _run(store, feed, amazon, rma, **kwargs)


def test_ib_lowest_price_below_floor_raised_to_floor():
    cs = _ib_case(min_price_df=_floors([{"upc": "12345678943", "min_price": 250.0}]))
    vendor = cs.vendors.loc[cs.vendors["productId"] == "P5"].iloc[0]
    assert vendor["lowest_vendor"] == "IB"
    row = _price(cs, "V5")
    assert row["new_price"] == 250.00
    assert row["compareAtPrice"] >= row["new_price"]


def test_ib_lowest_floor_below_price_is_noop():
    base = _price(_ib_case(), "V5")
    row = _price(_ib_case(min_price_df=_floors([{"upc": UPC.lstrip("0"), "min_price": 100.0}])), "V5")
    assert base["new_price"] == 200.00
    assert row["new_price"] == base["new_price"]
    assert row["compareAtPrice"] == base["compareAtPrice"]


def test_floor_upc_with_leading_zeros_matches_store_upc():
    for floor_upc in (UPC, UPC.lstrip("0")):
        cs = _ib_case(min_price_df=_floors([{"upc": floor_upc, "min_price": 250.0}]))
        assert _price(cs, "V5")["new_price"] == 250.00, floor_upc


@pytest.mark.parametrize("bad", ["12345678943.0", "1.2345678943E+10", "123-456-78943", "abc", ""])
def test_non_digit_floor_upc_ignored(bad):
    base = _price(_ib_case(), "V5")
    cs = _ib_case(min_price_df=_floors([{"upc": bad, "min_price": 250.0}]))
    assert _price(cs, "V5")["new_price"] == base["new_price"]


def test_bad_floor_row_does_not_block_good_row():
    cs = _ib_case(min_price_df=_floors([{"upc": "x1", "min_price": 999.0}, {"upc": UPC, "min_price": 250.0}]))
    assert _price(cs, "V5")["new_price"] == 250.00


def test_rma_floor_raised_column_flag():
    from rvpartstore.pricing import _apply_rma_min_price
    df = pandas.DataFrame({"upc": ["012345678943", "5"], "new_price": [10.0, 10.0],
                           "compareAtPrice": [10.0, 10.0]})
    out = _apply_rma_min_price(df, _floors([{"upc": "12345678943", "min_price": 20.0}]), "upc",
                               pandas.Series([True, True], index=df.index))
    assert list(out["rma_floor_raised"]) == [True, False]
    assert list(out["new_price"]) == [20.0, 10.0]


def test_helper_respects_mask():
    from rvpartstore.pricing import _apply_rma_min_price
    df = pandas.DataFrame({"upc": ["012345678943"], "new_price": [10.0], "compareAtPrice": [10.0]})
    out = _apply_rma_min_price(df, _floors([{"upc": UPC, "min_price": 20.0}]), "upc",
                               pandas.Series([False], index=df.index))
    assert list(out["new_price"]) == [10.0]
    assert not out["rma_floor_raised"].any()


@pytest.mark.parametrize("empty", [None, pandas.DataFrame(columns=["upc", "min_price"])])
def test_none_or_empty_min_price_identical_to_omitted(empty):
    a, b = _ib_case(), _ib_case(min_price_df=empty)
    pandas.testing.assert_frame_equal(a.prices.reset_index(drop=True), b.prices.reset_index(drop=True))
    pandas.testing.assert_frame_equal(a.inventory.reset_index(drop=True), b.inventory.reset_index(drop=True))
    pandas.testing.assert_frame_equal(a.vendors.reset_index(drop=True), b.vendors.reset_index(drop=True))


# --- lowest vendor not IB: not floored ---------------------------------------------------------
def test_lowest_vendor_not_ib_is_not_floored():
    feed = [make_feed_row(UPC, keystoneCost=40.0, PurolatorGroundAssessorials=5.0, keystoneQuantity=10)]
    amazon = make_amazon_df([{"price": 200.0, "quantity": 5, "seller-sku": "AU-KS-" + UPC, "status": "Active"}])
    store = [make_store_row("P10", "V10", UPC, price=10.00, quantity=0)]
    cs = _run(store, feed, amazon, min_price_df=_floors([{"upc": UPC, "min_price": 500.0}]))
    vendor = cs.vendors.loc[cs.vendors["productId"] == "P10"].iloc[0]
    assert vendor["lowest_vendor"] != "IB"
    row = _price(cs, "V10")
    assert row["new_price"] == 195.60
    assert row["compareAtPrice"] == 200.00


# --- RMA-only path ---------------------------------------------------------------------------------
def _rma_only(**kwargs):
    upc = "012345678950"
    amazon = make_amazon_df([{"price": 30.0, "quantity": 5, "seller-sku": "XX-IB-" + upc, "status": "Active"}])
    rma = make_rma_sheet_df([{"UPC": upc, "quantity on hand": "7", "Cost CAD @": 20.0}])
    store = [make_store_row("P6", "V6", upc, price=55.00, quantity=4, metafield_value="KS")]
    filler = [make_feed_row("000000000116", keystoneCost=1.0, keystoneQuantity=1)]
    return _run(store, filler, amazon, rma, **kwargs)


def test_rma_only_price_below_floor_raised():
    assert _price(_rma_only(), "V6")["new_price"] == 29.34  # 30 * 0.978
    cs = _rma_only(min_price_df=_floors([{"upc": "12345678950", "min_price": 50.0}]))
    row = _price(cs, "V6")
    assert row["new_price"] == 50.00
    assert row["compareAtPrice"] >= 50.00


def test_rma_only_floor_below_price_unchanged():
    base = _price(_rma_only(), "V6")
    row = _price(_rma_only(min_price_df=_floors([{"upc": "12345678950", "min_price": 5.0}])), "V6")
    assert row["new_price"] == base["new_price"]
    assert row["compareAtPrice"] == base["compareAtPrice"]


# --- loader -------------------------------------------------------------------------------------------
class _BoomDb:
    def connect(self):
        raise RuntimeError("table does not exist")


def test_loader_query_error_returns_empty_frame():
    df = sources.load_rma_min_prices(_BoomDb())
    assert isinstance(df, pandas.DataFrame)
    assert list(df.columns) == ["upc", "min_price"]
    assert df.empty


def test_loader_error_in_query_not_connect(monkeypatch):
    class Conn:
        closed = False

        def close(self):
            Conn.closed = True

    class Db:
        def connect(self):
            return Conn()

    def boom(conn, sql, *a, **k):
        raise RuntimeError("1146 table missing")

    monkeypatch.setattr(sources.db_mod, "run_query", boom)
    df = sources.load_rma_min_prices(Db())
    assert df.empty and list(df.columns) == ["upc", "min_price"]


def test_loader_zero_rows_returns_empty_frame(monkeypatch):
    class Conn:
        def close(self):
            pass

    class Db:
        def connect(self):
            return Conn()

    monkeypatch.setattr(sources.db_mod, "run_query", lambda conn, sql, *a, **k: ([], ["upc", "min_price"]))
    df = sources.load_rma_min_prices(Db())
    assert df.empty and list(df.columns) == ["upc", "min_price"]


def test_loader_returns_rows(monkeypatch):
    class Conn:
        def close(self):
            pass

    class Db:
        def connect(self):
            return Conn()

    monkeypatch.setattr(sources.db_mod, "run_query",
                        lambda conn, sql, *a, **k: ([("677917001309", 12.5)], ["upc", "min_price"]))
    df = sources.load_rma_min_prices(Db())
    assert list(df.columns) == ["upc", "min_price"]
    assert len(df) == 1 and float(df.iloc[0]["min_price"]) == 12.5


# --- main passes the frame -----------------------------------------------------------------------------
def test_main_passes_loaded_min_price_frame_to_compute_changes(monkeypatch):
    sentinel = _floors([{"upc": UPC, "min_price": 9.0}])
    snap = pandas.DataFrame({"x": [1]})
    monkeypatch.setattr(main_mod.shopify_client, "ShopifyClient", lambda s: object())
    monkeypatch.setattr(main_mod.db_mod, "Db", lambda s: object())
    monkeypatch.setattr(main_mod.snapshot_mod, "fetch_snapshot", lambda c, s: snap)
    monkeypatch.setattr(main_mod, "_enforce_tracking", lambda c, s, sn: None)
    monkeypatch.setattr(main_mod.orders_mod, "pull_open_orders",
                        lambda c, d, s, sn: {"inserted": 0, "skipped": 0, "errors": 0})
    for name, val in [("load_amazon_report", "amazon_df"), ("load_merged_feed", "feed"),
                      ("load_rma_sheet", "rma"), ("load_restricted_skus", "restr"),
                      ("load_map_list", "map"), ("load_upc_exceptions", "exc")]:
        monkeypatch.setattr(main_mod.sources, name, lambda *a, _v=val, **k: _v)
    monkeypatch.setattr(main_mod.sources, "amazon_report_mtime", lambda s: "ts")
    monkeypatch.setattr(main_mod.sources, "save_amazon_ib_prices", lambda *a, **k: None)
    monkeypatch.setattr(main_mod.sources, "load_rma_min_prices", lambda db: sentinel)
    seen = {}

    def fake_compute(*args, **kwargs):
        seen["args"] = args
        seen["kwargs"] = kwargs
        raise RuntimeError("stop here")  # main logs and returns

    monkeypatch.setattr(main_mod.pricing, "compute_changes", fake_compute)
    main_mod._upload_rv(types.SimpleNamespace(dry_run=False), False)
    passed = seen["kwargs"].get("min_price_df")
    if passed is None and len(seen["args"]) > 8:
        passed = seen["args"][8]
    assert passed is sentinel


# --- Rev 2: grade -> NEW-equivalent base ---------------------------------------------------------------
class _GConn:
    def close(self):
        pass


class _GDb:
    def connect(self):
        return _GConn()


def _patch_queries(monkeypatch, grade_rows=None, plain_rows=None, grade_fails=False, plain_fails=False):
    calls = []

    def fake(conn, sql, *a, **k):
        calls.append(sql)
        if "grade" in sql.lower():
            if grade_fails:
                raise RuntimeError("Unknown column grade")
            return grade_rows, ["upc", "min_price", "grade"]
        if plain_fails:
            raise RuntimeError("boom")
        return plain_rows, ["upc", "min_price"]

    monkeypatch.setattr(sources.db_mod, "run_query", fake)
    return calls


def test_loader_grade_converts_to_new_base(monkeypatch):
    rows = [("1", 100.0, "NW"), ("2", 85.0, "OB"), ("3", 70.0, "UE"), ("4", 60.0, "UG"),
            ("5", 1399.0, "UE"), ("6", 50.0, " ug "), ("7", 85.0, "ob"), ("8", 10.0, None),
            ("9", 10.0, "ZZ")]
    _patch_queries(monkeypatch, grade_rows=rows)
    df = sources.load_rma_min_prices(_GDb())
    assert list(df.columns) == ["upc", "min_price"]
    got = dict(zip(df["upc"], df["min_price"].astype(float)))
    exp = {"1": 100.0, "2": 100.0, "3": 100.0, "4": 100.0, "5": 1998.5714, "6": 83.3333,
           "7": 100.0, "8": 10.0, "9": 10.0}
    assert set(got) == set(exp)
    for k, v in exp.items():
        assert got[k] == pytest.approx(v, abs=0.01), k


def test_loader_grade_query_error_retries_without_grade_as_nw(monkeypatch):
    calls = _patch_queries(monkeypatch, plain_rows=[("1", 100.0), ("2", 55.5)], grade_fails=True)
    df = sources.load_rma_min_prices(_GDb())
    assert list(df.columns) == ["upc", "min_price"]
    assert dict(zip(df["upc"], df["min_price"].astype(float))) == {"1": 100.0, "2": 55.5}
    assert len(calls) == 2 and "grade" not in calls[1].lower()


def test_loader_both_queries_fail_returns_empty_no_exception(monkeypatch):
    _patch_queries(monkeypatch, grade_fails=True, plain_fails=True)
    df = sources.load_rma_min_prices(_GDb())
    assert isinstance(df, pandas.DataFrame)
    assert list(df.columns) == ["upc", "min_price"]
    assert df.empty

"""ISS reference data for the exact security and board requested."""

from .iss import BASE, ISSError, fetch, security_path, table


def instrument(ticker, market, board):
    security_path(ticker, market, board)
    path = f"securities/{ticker}.json"
    payload = fetch(path, **{"iss.only": "description,boards"})
    description = {
        row["name"]: row["value"]
        for row in table(payload, "description", ("name", "value"))
    }
    matches = [
        row for row in table(
            payload, "boards", ("secid", "boardid", "engine", "market", "currencyid")
        )
        if (row["secid"], row["engine"], row["market"], row["boardid"])
        == (ticker, "stock", market, board)
    ]
    if len(matches) != 1 or not description.get("ISIN") or not matches[0]["currencyid"]:
        raise ISSError(f"Cannot identify {ticker}/{market}/{board} in ISS reference data")
    entry = matches[0]
    return {
        "secid": ticker,
        "isin": description["ISIN"],
        "name": description.get("NAME"),
        "engine": "stock",
        "market": market,
        "board": board,
        "currency": entry["currencyid"],
        "price_basis": "raw_unadjusted",
        "price_unit": "quote_currency_per_share" if market == "shares" else "unverified_bond_quote",
        "board_history_from": entry.get("history_from"),
        "source": f"{BASE}/{path}",
    }

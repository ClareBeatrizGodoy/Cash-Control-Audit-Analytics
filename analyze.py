"""Analyze the cash book with SQL + pandas and save charts and a findings summary.

Run from the project folder (after scripts/load_to_sqlite.py):
    python3 analysis/analyze.py
Outputs go to outputs/: five PNG charts and findings.md.
"""
import math
import sqlite3
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "cash_book.db"
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)

BLUE, ORANGE, GRAY, RED = "#2a78d6", "#eb6834", "#8a8984", "#c0392b"
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"
plt.rcParams.update({
    "font.family": "sans-serif", "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": MUTED,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "figure.facecolor": "white", "axes.titlelocation": "left", "axes.titlesize": 13,
    "axes.titleweight": "bold", "axes.titlecolor": INK,
})
peso_fmt = mtick.FuncFormatter(lambda v, _: f"₱{v/1e3:,.0f}k" if abs(v) < 1e6 else f"₱{v/1e6:,.1f}M")


def q(sql):
    with sqlite3.connect(DB) as con:
        return pd.read_sql_query(sql, con)


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUT / name, dpi=180)
    plt.close(fig)
    print("saved outputs/" + name)


# ---------- load: one tidy table of income-statement lines ----------
lines = q("""
    SELECT e.entry_date, e.kind, e.party, e.amount, e.qty, e.unit_price, e.series, e.proof,
           a.code, a.title, a.acct_group
    FROM entries e JOIN accounts a ON a.code = e.account_code
    WHERE e.status = 'ok' AND e.kind IN ('sale', 'expense', 'return')
""")
lines["entry_date"] = pd.to_datetime(lines["entry_date"])
lines["signed"] = lines["amount"].where(lines["kind"] != "return", -lines["amount"])
lines["month"] = lines["entry_date"].dt.to_period("M").astype(str)

# ---------- 1. monthly sales vs costs, and net margin ----------
pnl = lines.pivot_table(index="month", columns="acct_group", values="signed", aggfunc="sum", fill_value=0)
pnl["costs"] = pnl["cost_of_production"] + pnl["operating_expense"]
pnl["net"] = pnl["sales"] - pnl["costs"]
pnl["net_margin"] = pnl["net"] / pnl["sales"]

fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8, 6.4), sharex=True, gridspec_kw={"height_ratios": [3, 2]})
x = range(len(pnl))
ax1.bar([i - 0.2 for i in x], pnl["sales"], 0.38, color=BLUE, label="Sales collected")
ax1.bar([i + 0.2 for i in x], pnl["costs"], 0.38, color=ORANGE, label="Costs paid")
ax1.yaxis.set_major_formatter(peso_fmt)
ax1.set_title("Monthly sales and costs (cash basis)")
ax1.legend(frameon=False, loc="upper left", ncols=2)
ax2.plot(list(x), pnl["net_margin"], color=INK, lw=2, marker="o", ms=7)
for i, v in enumerate(pnl["net_margin"]):
    ax2.annotate(f"{v:.0%}", (i, v), textcoords="offset points", xytext=(0, 9), ha="center", color=INK)
ax2.yaxis.set_major_formatter(mtick.PercentFormatter(1.0, decimals=0))
ax2.set_ylim(0, max(pnl["net_margin"]) * 1.3)
ax2.set_title("Net margin", fontsize=11)
ax2.set_xticks(list(x), [pd.Period(m).strftime("%b %Y") for m in pnl.index])
save(fig, "1_monthly_pnl.png")

# ---------- 2. cost structure ----------
costs = (lines[lines["acct_group"].isin(["cost_of_production", "operating_expense"])]
         .groupby("title")["signed"].sum().sort_values())
top = costs.tail(7)
other = costs.drop(top.index).sum()
top = pd.concat([pd.Series({"All other costs": other}), top])
share = top / costs.sum()
fig, ax = plt.subplots(figsize=(8, 4.4))
ax.barh(top.index, top.values, color=[GRAY] + [BLUE] * (len(top) - 1), height=0.6)
for i, (v, s) in enumerate(zip(top.values, share.values)):
    ax.text(v, i, f"  {s:.0%}", va="center", color=INK)
ax.xaxis.set_major_formatter(peso_fmt)
ax.grid(axis="y", visible=False)
ax.set_title("Where the cash goes: feed is the business")
save(fig, "2_cost_structure.png")

# ---------- 3. customer concentration ----------
eggs = lines[(lines["kind"] == "sale") & (lines["code"] == "S1")]
by_buyer = eggs.groupby("party").agg(sales=("amount", "sum"), trays=("qty", "sum"))
by_buyer["price"] = by_buyer["sales"] / by_buyer["trays"]
by_buyer = by_buyer.sort_values("sales")
share_b = by_buyer["sales"] / by_buyer["sales"].sum()
fig, ax = plt.subplots(figsize=(8, 3.8))
ax.barh(by_buyer.index, share_b, color=[ORANGE if s > 0.5 else BLUE for s in share_b], height=0.6)
for i, (s, p) in enumerate(zip(share_b, by_buyer["price"])):
    ax.text(s, i, f"  {s:.0%} of egg sales · ₱{p:,.0f}/tray", va="center", color=INK, fontsize=9)
ax.xaxis.set_major_formatter(mtick.PercentFormatter(1.0, decimals=0))
ax.set_xlim(0, 1.25)
ax.grid(axis="y", visible=False)
ax.set_title(f"One buyer takes {share_b.max():.0%} of egg sales")
ax.set_xticks([0, .25, .5, .75, 1])
save(fig, "3_customer_concentration.png")

# ---------- 4. egg price per tray, weekly, with outliers ----------
eggs = eggs.assign(week=eggs["entry_date"].dt.to_period("W-SUN").dt.start_time)
weekly = eggs.groupby("week").apply(lambda g: g["amount"].sum() / g["qty"].sum(), include_groups=False)
monthly_avg = eggs.groupby("month").apply(lambda g: g["amount"].sum() / g["qty"].sum(), include_groups=False)
eggs["month_avg"] = eggs["month"].map(monthly_avg)
outliers = eggs[eggs["unit_price"] < 0.85 * eggs["month_avg"]]
fig, ax = plt.subplots(figsize=(8, 3.8))
ax.scatter(eggs["entry_date"], eggs["unit_price"], s=10, color=GRAY, alpha=0.35, label="Each sale")
ax.plot(weekly.index, weekly.values, color=BLUE, lw=2, label="Weekly average")
ax.scatter(outliers["entry_date"], outliers["unit_price"], s=70, color=RED, edgecolor="white", lw=1.5, zorder=3,
           label="Priced >15% below the month's average")
for _, r in outliers.iterrows():
    ax.annotate(f'₱{r["unit_price"]:.0f}/tray, {r["party"]}', (r["entry_date"], r["unit_price"]),
                textcoords="offset points", xytext=(-10, 10), ha="right", color=INK, fontsize=9)
ax.yaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"₱{v:,.0f}"))
ax.set_title("Egg price per tray")
ax.legend(frameon=False, loc="upper left", fontsize=9, ncols=3)
ax.set_ylim(170, eggs["unit_price"].max() + 25)
save(fig, "4_egg_price.png")

# ---------- 5. Benford's law test on payment amounts ----------
pays = lines[(lines["kind"] == "expense") & (lines["amount"] >= 10)]
first = pays["amount"].astype(int).astype(str).str[0].astype(int)
observed = first.value_counts(normalize=True).reindex(range(1, 10), fill_value=0)
expected = pd.Series({d: math.log10(1 + 1 / d) for d in range(1, 10)})
mad = (observed - expected).abs().mean()  # mean absolute deviation (Nigrini's conformity measure)
verdict = ("close conformity" if mad < 0.006 else "acceptable conformity" if mad < 0.012
           else "marginal conformity" if mad < 0.015 else "nonconformity")
fig, ax = plt.subplots(figsize=(8, 3.8))
ax.bar(observed.index, observed.values, color=BLUE, width=0.6, label="Actual payments")
ax.plot(expected.index, expected.values, color=ORANGE, lw=2, marker="o", ms=7, label="Benford's law expects")
ax.yaxis.set_major_formatter(mtick.PercentFormatter(1.0, decimals=0))
ax.set_xticks(range(1, 10))
ax.set_xlabel("First digit of the payment amount")
ax.set_title(f"Benford's law test: {len(pays)} payments, MAD {mad:.4f} ({verdict})")
ax.legend(frameon=False)
save(fig, "5_benford.png")

# ---------- findings summary ----------
split = q("""SELECT entry_date, party, COUNT(*) n, SUM(amount) total FROM entries
             WHERE status='ok' AND kind='expense' AND series='PCV'
             GROUP BY entry_date, party HAVING COUNT(*) >= 3 AND SUM(amount) > 3000""")
weak = lines[(lines["kind"] == "expense") & (lines["proof"].isin(["AR", "NONE"]))]
personal = lines[lines["code"] == "N4"]["amount"].sum()
counts = q("SELECT * FROM cash_counts WHERE ABS(variance) >= 0.01")
total_sales = pnl["sales"].sum()
top_buyer = by_buyer["sales"].idxmax()
feed_share = costs.get("Feeds Expense", 0) / costs.sum()
lost = ((outliers["month_avg"] - outliers["unit_price"]) * outliers["qty"]).sum()

md = f"""# Findings

*Generated by `analysis/analyze.py` from {len(lines):,} cash book lines, {lines['entry_date'].min():%b %d} to {lines['entry_date'].max():%b %d, %Y}. All data is fictional.*

## Business performance
- Sales collected: **₱{total_sales:,.0f}**; net profit (cash basis) **₱{pnl['net'].sum():,.0f}**, a **{pnl['net'].sum()/total_sales:.0%}** net margin.
- Margins swing from **{pnl['net_margin'].min():.0%}** to **{pnl['net_margin'].max():.0%}** a month. On a cash basis, timing drives this: months with five feed deliveries, and the one-time ₱285,000 pullet purchase in September, pull the margin down.
- Feed is **{feed_share:.0%}** of all costs, so a ₱50 rise per sack moves profit more than every office cost combined.
- **{top_buyer}** buys **{by_buyer['sales'].max()/by_buyer['sales'].sum():.0%}** of all eggs, at the lowest average price (₱{by_buyer.loc[top_buyer, 'price']:,.0f}/tray against ₱{by_buyer['price'].max():,.0f} from walk-in buyers). That is a concentration risk and a pricing lever.

## Control exceptions found
| Check | Result |
|---|---|
| Split payments under the ₱3,000 limit | {len(split)} case(s): {', '.join(f"{r.party} on {r.entry_date}, {r.n} vouchers, ₱{r.total:,.0f}" for r in split.itertuples()) or 'none'} |
| Payments with weak or no proof (AR or none) | {len(weak)} payments, ₱{weak['amount'].sum():,.0f} |
| Personal or family spending through the company | ₱{personal:,.0f} |
| Underpriced sales (>15% below the month's average) | {len(outliers)} sale(s), about ₱{lost:,.0f} in lost revenue |
| Cash counts that did not match | {len(counts)}: {', '.join(f"{r.fund} {r.count_date} ({r.variance:+,.0f})" for r in counts.itertuples())} |
| Benford's law, first digit of payments | MAD {mad:.4f}, {verdict} |

**On the Benford result:** routine petty cash payments cluster in narrow price ranges (meals ₱350-650, water ₱120-180), so they are not expected to follow Benford's law. A failing test here points at *where to look*, not at fraud. This limitation is worth explaining in an interview.

## Charts
![](1_monthly_pnl.png)
![](2_cost_structure.png)
![](3_customer_concentration.png)
![](4_egg_price.png)
![](5_benford.png)
"""
(OUT / "findings.md").write_text(md, encoding="utf-8")
print("saved outputs/findings.md")

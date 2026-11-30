"""Generate a realistic, entirely made-up cash book for a small egg (layer) farm.

Every company, person, buyer and supplier name here is fictional.
The records follow the same rules the Cash Control page enforces
(petty cash limit, fund never above its fixed amount, no negative cash),
and a handful of control problems are planted on purpose so the SQL /
Python audit checks have something to find.

Outputs (in the data/ folder):
  sample_data.json        records in the page's own format (txns, counts, config)
  sample_cash_book.csv    the same layout as the page's "Download for Excel" button
  sample_cash_counts.csv  the cash counts
"""
import csv
import datetime as dt
import json
import random
from pathlib import Path

random.seed(7)  # same data every run
OUT = Path(__file__).resolve().parent.parent / "data"
START, END = dt.date(2026, 7, 1), dt.date(2026, 11, 28)
IMPREST, PCV_MAX = 10000, 3000

CONFIG = {
    "company": "SAMPLE POULTRY FARM INC.",
    "address": "Brgy. Sample, Demo City, Philippines",
    "imprest": IMPREST, "pcvMax": PCV_MAX, "weekStart": 1, "lateDays": 2,
    "people": "Lorna Abad (Accountant), Ramon Dela Cruz (Finance Manager), Teresita Gomez (Owner), "
              "Jun Bacalso, Nonoy Ybanez, Dodong Lumapas, Arnel Sabanal",
}
ACCT, FM, OWNER = "Lorna Abad (Accountant)", "Ramon Dela Cruz (Finance Manager)", "Teresita Gomez (Owner)"
WORKERS = ["Jun Bacalso", "Nonoy Ybanez", "Dodong Lumapas", "Arnel Sabanal"]
BUYERS = [  # name, base price per tray, typical trays
    ("Mercado Egg Dealer (R. Tan)", 238, (40, 60)),
    ("Golden Crust Bakery", 252, (12, 20)),
    ("Tindahan ni Aling Nena", 262, (5, 10)),
    ("St. Jude Carinderia", 258, (4, 8)),
    ("Mabuhay Bakeshop", 250, (10, 16)),
    ("Walk-in buyer", 270, (1, 4)),
]
ACC_TITLE = {
    "S1": "Sales – Eggs", "S2": "Sales – Live Birds", "S3": "Sales – Dressed Chicken",
    "S4": "Sales – Culls and Spent Hens", "S5": "Other Income", "C1": "Feeds Expense",
    "C2": "Chicks and Pullets", "C3": "Medicines and Vaccines", "C4": "Production Supplies",
    "C5": "Direct Labor – Farm", "C6": "Farm Meals and Rations", "C7": "Farm Expense",
    "O1": "Salaries and Wages – Office", "O2": "Transportation Expense", "O3": "Fuel and Oil Expense",
    "O4": "Repairs and Maintenance Expense", "O5": "Utilities Expense", "O6": "Representation Expense",
    "O7": "Professional Fees", "O8": "Taxes and Licenses", "O9": "Office Supplies Expense",
    "O10": "Miscellaneous Expense", "N1": "Advances to Employees", "N2": "Construction in Progress",
    "N3": "Machinery and Equipment", "N4": "Advances to Stockholders",
}
FUND = {"PCF": "Petty Cash Fund", "MAIN": "Main Cash", "OWNER": "Owner (outside)", "BANK": "Bank"}

txns, counts = [], []
bal = {"PCF": 0.0, "MAIN": 0.0}
seq = {"PCV": 0, "CV": 0, "SR": 0, "RC": 0, "TR": 0}
or_no = [41000]
rr_no = [0]


def r2(x):
    return round(x + 1e-9, 2)


def nxt(series):
    seq[series] += 1
    return f"2026-{seq[series]:03d}"


def stamp(d, late_days=0):
    """Entry time in UTC; 00:00-09:59 UTC is 8am-6pm in the Philippines. Entries in a day stay in order."""
    stamp.n = getattr(stamp, "n", 0) + 1
    t = dt.datetime.combine(d + dt.timedelta(days=late_days), dt.time(0, 30)) + dt.timedelta(seconds=stamp.n % 30000)
    return t.strftime("%Y-%m-%dT%H:%M:00.000Z")


def eff(t):
    e = {"PCF": 0.0, "MAIN": 0.0}
    a = t["amount"]
    if t.get("status") == "void" or t["kind"] == "spoiled":
        return e
    if t["kind"] == "expense":
        e[t["fund"]] -= a
    elif t["kind"] == "sale":
        e["MAIN"] += a
    elif t["kind"] == "return":
        e[t["fund"]] += a
    elif t["kind"] == "transfer":
        if t["from"] in e: e[t["from"]] -= a
        if t["to"] in e: e[t["to"]] += a
    return e


def record(t, d, late=0):
    t.setdefault("status", "ok")
    t.update(date=d.isoformat(), at=stamp(d, late), by="demo")
    t["amount"] = r2(t["amount"])
    t["id"] = f'{t["series"]}_{t["no"]}'
    for f, v in eff(t).items():
        bal[f] = r2(bal[f] + v)
    assert bal["PCF"] >= -0.001 and bal["MAIN"] >= -0.001 and bal["PCF"] <= IMPREST + 0.001, (t, bal)
    txns.append(t)
    return t


def transfer(d, frm, to, amount, part, ref=""):
    return record({"kind": "transfer", "series": "TR", "no": nxt("TR"), "amount": amount, "part": part,
                   "appr": OWNER, "from": frm, "to": to, "ref": ref, "signed": True}, d)


def replenish(d):
    need = r2(IMPREST - bal["PCF"])
    if need < 1:
        return
    if bal["MAIN"] < need:
        transfer(d, "BANK", "MAIN", 50000, "Bank withdrawal for operating cash", "Withdrawal slip")
    rr_no[0] += 1
    transfer(d, "MAIN", "PCF", need, "Replenishment of petty cash fund", f"Replenishment request RR-2026-{rr_no[0]:03d}")


def proof(kind):
    if kind == "OR":
        or_no[0] += random.randint(3, 400)
        return "OR", str(or_no[0])
    if kind == "AR":
        return "AR", ""
    return kind, ""


def pay(d, payee, acct, amount, part, ev="OR", fund=None, why="", late=0, appr=None):
    amount = r2(amount)
    fund = fund or ("PCF" if amount <= PCV_MAX else "MAIN")
    if fund == "PCF" and bal["PCF"] < amount:
        replenish(d)
    if fund == "MAIN" and bal["MAIN"] < amount:
        transfer(d, "BANK", "MAIN", max(50000, round(amount - bal["MAIN"] + 30000, -4)),
                 "Bank withdrawal for operating cash", "Withdrawal slip")
    ev_kind, ev_no = proof(ev)
    series = "PCV" if fund == "PCF" else "CV"
    return record({"kind": "expense", "series": series, "no": nxt(series), "amount": amount, "part": part,
                   "appr": appr or (FM if fund == "PCF" else OWNER), "fund": fund, "payee": payee, "acct": acct,
                   "ev": ev_kind, "evno": ev_no, "why": why, "signed": True}, d, late)


def sell(d, buyer, acct, qty, unit, price, part):
    return record({"kind": "sale", "series": "SR", "no": nxt("SR"), "amount": qty * price, "part": part,
                   "appr": FM, "buyer": buyer, "acct": acct, "qty": qty, "unit": unit, "price": price,
                   "collector": random.choice([ACCT, WORKERS[0]]), "signed": True, "fund": "MAIN"}, d)


def give_back(d, original, amount, part):
    fund = original["fund"] if bal[original["fund"]] + amount <= IMPREST or original["fund"] == "MAIN" else "MAIN"
    return record({"kind": "return", "series": "RC", "no": nxt("RC"), "amount": amount, "part": part,
                   "appr": FM, "fund": fund, "payee": original["payee"], "acct": original["acct"],
                   "link": f'{original["series"]} {original["no"]}', "signed": True}, d)


DENOMS = [1000, 500, 200, 100, 50, 20, 10, 5, 1, 0.25]


def count(d, fund, short=0.0, note=""):
    book = bal[fund]
    if short > 0:
        short = min(short, book // 2)  # can't be short more than what's in the box
    counted = r2(book - short)
    left, pieces = counted, []
    for den in DENOMS:
        n = int(left // den)
        pieces.append(n)
        left = r2(left - n * den)
    counts.append({"id": f"count-{fund}-{d}", "fund": fund, "date": d.isoformat(), "counted": counted, "book": book,
                   "variance": r2(counted - book), "pieces": pieces, "by": ACCT if fund == "PCF" else OWNER,
                   "wit": FM, "note": note, "uid": "demo", "at": stamp(d)})


# ---------------- simulation ----------------
transfer(START, "OWNER", "PCF", IMPREST, "Setting up the petty cash fund", "Owner's capital")
transfer(START, "OWNER", "MAIN", 150000, "Opening main cash counted with the owner", "Owner's capital")

advances_open = []
late_days = set(random.sample(range(10, 140), 5))
no_proof_days = {dt.date(2026, 7, 22): "Tricycle driver left before signing an AR",
                 dt.date(2026, 8, 13): "Receipt lost on the way back from town",
                 dt.date(2026, 9, 30): "Vendor at the market had no receipt and could not write",
                 dt.date(2026, 10, 25): "Paid on Sunday, no one to sign",
                 dt.date(2026, 11, 21): "Receipt got wet and unreadable"}
birds = 5000
day = START
i = 0
while day <= END:
    wd = day.weekday()  # 0 = Monday
    price_drift = (day - START).days * 0.08  # egg prices creep up over the months

    # --- egg sales (every day except Sunday) ---
    if wd != 6:
        trays_today = int(birds * random.uniform(0.80, 0.88) / 30 * 0.97)  # ~3% cracked or kept
        for name, base, (lo, hi) in random.sample(BUYERS[1:], random.randint(2, 4)):
            qty = min(random.randint(lo, hi), trays_today)
            trays_today -= qty
            price = round(base + price_drift + random.choice([-5, 0, 0, 5]))
            sell(day, name, "S1", qty, "trays", price, "Eggs, medium and large")
        if trays_today > 0:  # the dealer picks up the rest in bulk
            dealer, base, _ = BUYERS[0]
            sell(day, dealer, "S1", trays_today, "trays", round(base + price_drift + random.choice([-5, 0, 5])),
                 "Eggs, assorted sizes, bulk")

    # --- planted anomaly: unusually cheap bulk sale ---
    if day == dt.date(2026, 11, 18):
        sell(day, "Mercado Egg Dealer (R. Tan)", "S1", 60, "trays", 180, "Eggs")

    # --- occasional other income ---
    if day.day in (10, 25):
        sell(day, "Lumad Vegetable Growers", "S5", random.randint(40, 70), "sacks", 45, "Chicken manure")
    if day in (dt.date(2026, 8, 8), dt.date(2026, 10, 3)):
        sell(day, "Carmen Lechon House", "S4", 220, "heads", 185, "Spent hens culled from House 2")

    # --- spoiled sales receipt, properly recorded ---
    if day == dt.date(2026, 8, 20):
        n = nxt("SR")
        record({"kind": "spoiled", "series": "SR", "no": n, "amount": 0, "part": "Spoiled or cancelled form",
                "status": "void", "voidWhy": "Torn while writing; kept and marked VOID", "id": f"SR_{n}"}, day)

    # --- weekly feeds from main cash (Monday) ---
    if wd == 0:
        sacks = random.randint(74, 80)
        pay(day, "Northpoint Feeds Supply", "C1", sacks * (1650 + round(price_drift / 4)),
            f"{sacks} sacks layer mash")

    # --- weekly farm payroll (Saturday) ---
    if wd == 5:
        days_worked = sum(random.choice([6, 6, 6, 5]) for _ in WORKERS)
        pay(day, "Farm workers (see payroll sheet)", "C5", days_worked * 450, "Farm payroll for the week", ev="PS")

    # --- office salaries (15th and last day of month) ---
    if day.day == 15 or (day + dt.timedelta(days=1)).month != day.month:
        pay(day, "Office staff (see payroll sheet)", "O1", 18000, "Office salaries, half month", ev="PS")

    # --- monthly bills ---
    if day.day == 5:
        pay(day, "Electric Cooperative", "O5", random.randint(6200, 8900), "Electricity, farm and office")
        pay(day, "Water District", "O5", random.randint(900, 1600), "Water bill")
    if day.day == 12:
        pay(day, "VetCare Agrivet Supply", "C3", random.randint(8000, 14500), "Monthly vaccines and vitamins")

    # --- one-off big purchases ---
    if day == dt.date(2026, 9, 14):
        pay(day, "Highland Pullet Growers", "C2", 1000 * 285, "1,000 ready-to-lay pullets for House 3")
        birds += 1000
    if day == dt.date(2026, 10, 19):
        pay(day, "Bayanihan Hardware", "N3", 38500, "Automatic water pump with installation")
    if day == dt.date(2026, 8, 26):
        pay(day, "Municipal Treasurer", "O8", 4850, "Business permit renewal fees")

    # --- planted: personal / family spending through the company ---
    if day == dt.date(2026, 9, 3):
        pay(day, "Family grocery store", "N4", 6480, "Groceries for owner's family", fund="MAIN")
    if day == dt.date(2026, 11, 7):
        pay(day, "School cashier", "N4", 12000, "Tuition of owner's child", fund="MAIN")

    # --- daily petty cash ---
    if wd != 6:
        late = 5 if i in late_days else 0
        meals = pay(day, random.choice(["Cogon Market vendor", "Sari-sari store near farm"]), "C6",
                    random.randint(350, 650), "Rice and viand for farm staff", ev="AR", late=late)
        pay(day, "Purified water refilling station", "O10", random.choice([120, 150, 180]), "Drinking water")
        for _ in range(random.randint(1, 3)):
            kind = random.choices(["fare", "med", "trays", "fuel", "repair", "load", "office"],
                                  [30, 15, 15, 15, 10, 8, 7])[0]
            if kind == "fare":
                pay(day, "Tricycle / jeepney fares", "O2", random.randint(80, 350), "Fares to town for errands", ev="AR")
            elif kind == "med":
                pay(day, "VetCare Agrivet Supply", "C3", random.randint(380, 2400), "Vitamins and electrolytes")
            elif kind == "trays":
                pay(day, "Paper Tray Depot", "C4", random.randint(4, 15) * 120, "Egg trays (100 pcs per bundle)")
            elif kind == "fuel":
                f = pay(day, "Highway Fuel Station", "O3", random.randint(500, 1500), "Gasoline for delivery motorcycle")
                if random.random() < 0.15:
                    give_back(day, f, random.choice([20, 35, 50, 80]), f'Change returned from {f["series"]} {f["no"]}')
            elif kind == "repair":
                pay(day, "Bayanihan Hardware", "O4", random.randint(180, 2700), "Hardware for cage repairs",
                    ev=random.choice(["OR", "OR", "AR"]))
            elif kind == "load":
                pay(day, "Load retailer", "O5", random.choice([300, 500]), "Mobile load for office phone", ev="AR")
            else:
                pay(day, "Campus Bookstore Supply", "O9", random.randint(150, 900), "Bond paper, ink and folders")

    # --- planted: payment with no proof ---
    if day in no_proof_days:
        pay(day, "Tricycle driver", "O2", random.choice([250, 300, 400]), "Hauling feeds from highway",
            ev="NONE", why=no_proof_days[day])

    # --- planted: split payment to stay under the petty cash limit ---
    if day == dt.date(2026, 10, 14):
        replenish(day)
        for amt in (2950, 2880, 2990):
            pay(day, "R. Dagatan Hardware", "O4", amt, "Cage wire and fittings", ev="AR")

    # --- planted: voucher number skipped (paper form never accounted for) ---
    if day == dt.date(2026, 9, 9):
        nxt("PCV")

    # --- planted: wrong entry voided and re-entered ---
    if day == dt.date(2026, 10, 2):
        bad = pay(day, "VetCare Agrivet Supply", "C3", 1850, "Antibiotics for House 1")
        bad.update(status="void", voidWhy="Wrong amount encoded; re-entered with the correct amount",
                   voidBy="demo", voidAt=stamp(day))
        bal[bad["fund"]] = r2(bal[bad["fund"]] + bad["amount"])  # undo its effect
        pay(day, "VetCare Agrivet Supply", "C3", 1580, "Antibiotics for House 1")

    # --- cash advances to workers, paid back later ---
    if day.day in (2, 17) and wd != 6:
        w = random.choice(WORKERS)
        adv = pay(day, w, "N1", random.choice([1000, 1500, 2000]), "Cash advance, to be deducted from wages", ev="AR")
        advances_open.append((adv, day))
    for adv, d0 in list(advances_open):
        if (day - d0).days >= 14 and wd == 5 and day < dt.date(2026, 11, 1):
            give_back(day, adv, adv["amount"], f'Cash advance paid back, {adv["series"]} {adv["no"]}')
            advances_open.remove((adv, d0))

    # --- weekly deposit when main cash is high ---
    if wd in (2, 5) and bal["MAIN"] > 160000:
        dep = round(bal["MAIN"] - 70000, -3)
        transfer(day, "MAIN", "BANK", dep, "Deposit of sales collections", f"Deposit slip DS-{random.randint(10000, 99999)}")

    # --- Friday close: count, Saturday morning: replenish ---
    if wd == 4:
        if day == dt.date(2026, 9, 25):
            count(day, "PCF", short=350, note="Fare paid but voucher not yet made; driver to sign an AR")
        else:
            count(day, "PCF")
        if day.isocalendar()[1] % 2 == 0:
            if day == dt.date(2026, 11, 13):
                count(day, "MAIN", short=-20, note="Extra P20 found; likely change not given to a buyer")
            else:
                count(day, "MAIN")
    if wd == 5:
        replenish(day)

    # --- one weekend round-number payment (planted) ---
    if day == dt.date(2026, 11, 1):
        pay(day, "Barangay tanod", "O10", 2000, "Assistance", ev="AR")

    day += dt.timedelta(days=1)
    i += 1

# ---------------- write files ----------------
data = {"config": CONFIG, "txns": txns, "counts": counts}
(OUT / "sample_data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))

with open(OUT / "sample_cash_book.csv", "w", newline="", encoding="utf-8-sig") as fh:
    w = csv.writer(fh)
    w.writerow(["Date", "Series", "No.", "Type", "Status", "Payee/Buyer", "Particulars", "Account", "Fund/From", "To",
                "Cash in", "Cash out", "Proof", "Receipt no.", "Approved by", "Void reason"])
    for t in sorted(txns, key=lambda t: (t["date"], t["at"])):
        e = {"PCF": 0, "MAIN": 0} if t["kind"] == "spoiled" else eff({**t, "status": "ok"})
        io = e["PCF"] + e["MAIN"]
        tr = t["kind"] == "transfer"
        w.writerow([t["date"], t["series"], t["no"], t["kind"], t["status"], t.get("payee") or t.get("buyer") or "",
                    t["part"], ACC_TITLE.get(t.get("acct"), ""), FUND[t["from"]] if tr else FUND[t.get("fund") or "MAIN"],
                    FUND[t["to"]] if tr else "", t["amount"] if tr else (io if io > 0 else ""),
                    t["amount"] if tr else (-io if io < 0 else ""), t.get("ev", ""), t.get("evno", ""),
                    t.get("appr", ""), t.get("voidWhy", "")])

with open(OUT / "sample_cash_counts.csv", "w", newline="", encoding="utf-8-sig") as fh:
    w = csv.writer(fh)
    w.writerow(["Date", "Fund", "Per records", "Counted", "Difference", "Counted by", "Witness", "Note"])
    for c in counts:
        w.writerow([c["date"], FUND[c["fund"]], c["book"], c["counted"], c["variance"], c["by"], c["wit"], c["note"]])

sales = sum(t["amount"] for t in txns if t["kind"] == "sale")
print(f"{len(txns)} cash book entries, {len(counts)} cash counts, {START} to {END}")
print(f"Sales collected: P{sales:,.2f} | Petty cash now P{bal['PCF']:,.2f} | Main cash now P{bal['MAIN']:,.2f}")

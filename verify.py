"""Compare synthetic journals in reviewed Kamra snapshots. No Frappe site needed."""
import argparse
import ast
import hashlib
import json
from datetime import date, datetime
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

CASHIER_SHA = "40ca989658224f2c8767932e82063313d56f7c31a125a2992107c33cdf5f5f62"
API_FILES = {
    "92c46e9fd0487dad56e37ba2264fb687edb240db0d3d9225f21add160795e9bb":
        "074897481ce095096dd78a5645e860fe6b5e2fb6",
    "06ca35005ade9cc7ac2e367606160b7c924d3bd2301b7bc65057b55538074383":
        "420f7fb3064be64e2765e1606d1fcfc1441a75bf",
}


def text_and_hash(path):
    text = path.read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()


def expect(actual, expected, context):
    if actual != expected:
        raise AssertionError(f"{context}: observed {actual!r}, expected {expected!r}")


class Record(dict):
    """Only the field access and persistence used by the selected functions."""
    __getattr__ = dict.__getitem__

    def save(self, **_):
        return self


class Journal:
    """Minimal Frappe adapter. No site, roles, network, payment or real data."""
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("CREATE TABLE 'tabCashier Transaction' "
                          "(session TEXT, kind TEXT, mode TEXT, amount INTEGER)")
        self.db = self
        self.shifts = {}
        self.handovers = {}

    def add(self, shift, kind, amount):
        self.conn.execute("INSERT INTO 'tabCashier Transaction' VALUES (?,?,?,?)",
                          (shift, kind, "Cash", amount))

    def sql(self, query, session, as_dict):
        expect(as_dict, True, "result format")
        return [Record(row) for row in self.conn.execute(
            query.replace("%s", "?"), (session,))]

    def get_value(self, doctype, fields, column):
        expect((doctype, column), ("Shift Handover", "name"), "lookup")
        key = (fields["property"], fields["shift_date"], fields["shift"])
        return key if key in self.handovers else None

    def get_doc(self, doc, key=None):
        if doc == "Cashier Session":
            return self.shifts[key]
        if doc == "Shift Handover":
            return self.handovers[key]
        expect(doc["doctype"], "Shift Handover", "insert")
        def insert(**_):
            k = (doc["property"], doc["shift_date"], doc["shift"])
            expect(k in self.handovers, False, "duplicate header")
            self.handovers[k] = Record(doc)
        return SimpleNamespace(insert=insert)


def load_reviewed_functions(path):
    text, digest = text_and_hash(path)
    expect(digest, CASHIER_SHA, "Unknown cashier.py, refusing to execute")
    names = {"_recompute_session_totals", "_sync_shift_handover"}
    constants = {"CASH_MODES", "CARD_MODES", "_TOTAL_FIELDS"}
    selected = []
    for item in ast.parse(text).body:
        if isinstance(item, ast.FunctionDef) and item.name in names:
            selected.append(item)
        if isinstance(item, ast.Assign) and len(item.targets) == 1:
            target = item.targets[0]
            if isinstance(target, ast.Name) and target.id in constants:
                selected.append(item)
    expect(len(selected), 5, "AST selection")
    namespace = {}
    exec(compile(ast.Module(selected, type_ignores=[]), "cashier.py", "exec"), namespace)
    return namespace


def simulate(code, kind, extra_refund, extra_out, second_authorization, slot):
    """Model the rows already recorded. The model deliberately has no write API."""
    db = Journal()
    code["frappe"] = db
    try:
        db.add("A", "Payment", 60)
        db.add("B", "Payment", 25)
        for _ in range(1 + extra_refund):
            db.add("A", "Refund", -20)
        for _ in range(1 + extra_out):
            db.add("A", kind, -15)
        for name, hour in (("A", 10), ("B", 11 if slot == "same" else 15)):
            session = db.shifts[name] = Record(
                property="DEMO", name=name, opening_float=0, user="SYNTHETIC",
                closed_at=datetime(2026, 1, 3, hour), business_date="2026-01-03",
                close_notes="", counted_cash=25 - (15 if name == "A" and second_authorization else 0),
                variance=0)
            totals = code["_recompute_session_totals"](name)
            session.variance = session.counted_cash - totals["expected_cash"]
            code["_sync_shift_handover"](session)

        a, b = db.shifts["A"], db.shifts["B"]
        key = ("DEMO", date(2026, 1, 3), "Morning")
        values = dict(a_cash=a.system_cash, b_cash=b.system_cash,
                      net=a.system_cash + b.system_cash, a_expected=a.expected_cash,
                      a_counted=a.counted_cash, a_variance=a.variance,
                      a_out=a.paid_outs + a.petty_cash,
                      morning=db.handovers[key].cash_collected,
                      handovers=len(db.handovers))
        target = 25 - 20 * extra_refund - 15 * extra_out
        count = 10 if second_authorization else 25
        expect(values, dict(a_cash=40 - 20 * extra_refund, b_cash=25,
                            net=65 - 20 * extra_refund, a_expected=target,
                            a_counted=count, a_variance=count - target,
                            a_out=15 * (1 + extra_out),
                            morning=25 if slot == "same" else 40 - 20 * extra_refund,
                            handovers=1 if slot == "same" else 2),
               (kind, extra_refund, extra_out, second_authorization, slot))
        return values
    finally:
        db.conn.close()


def run(root):
    # Accept a local checkout or a flat directory containing the two source files.
    backend = root / "kamra" / "cashier.py"
    frontend = root / "frontend" / "src" / "lib" / "api.ts"
    if not backend.exists():
        backend, frontend = root / "cashier.py", root / "api.ts"
    rev = API_FILES.get(text_and_hash(frontend)[1])
    if rev is None:
        raise ValueError("Unreviewed api.ts version")
    code = load_reviewed_functions(backend)
    modules = {
        "kamra.localization": SimpleNamespace(instant_payment_modes=lambda pack: (),
                                               pack_for=lambda prop: {},
                                               amount_text=lambda p, v: str(v)),
        "kamra.ledger": SimpleNamespace(calc_digits=lambda p: 2,
                                        cent_tol=lambda x, digits: x),
        "frappe.utils": SimpleNamespace(getdate=date.fromisoformat),
    }
    cases = [
        ("once", 0, 0, False),
        ("out_repeated", 0, 1, False),
        ("refund_repeated", 1, 0, False),
        ("independent_out", 0, 1, True),
    ]
    results = []
    with patch.dict(sys.modules, modules):
        for kind in ("Paid Out", "Petty Cash"):
            for slot in ("same", "different"):
                for case, refund, outgoing, authorized in cases:
                    values = simulate(code, kind, refund, outgoing, authorized, slot)
                    results.append(dict(kind=kind, slot=slot, case=case, **values))
    helper = Path(__file__).with_name("transport.mjs")
    transport = json.loads(subprocess.check_output(
        ["node", "--disable-warning=ExperimentalWarning", str(helper), str(frontend)],
        text=True, encoding="utf8"))
    expect(len(transport), 4, "transport tests")
    return dict(ref=rev, transport=transport, journals=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshots", nargs="+", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    for source in args.snapshots:
        result = run(source)
        if args.json:
            print(json.dumps(result, ensure_ascii=True, sort_keys=True))
        else:
            print(f'{result["ref"][:10]}  PASS  {len(result["journals"])} journal, '
                  f'{len(result["transport"])} transport')
            print("Case                 A+B net    morning  A expected  A counted  A variance")
            for row in result["journals"][:4]:
                print(f'{row["case"]:<20}{row["net"]:>8.0f}{row["morning"]:>11.0f}'
                      f'{row["a_expected"]:>12.0f}{row["a_counted"]:>11.0f}'
                      f'{row["a_variance"]:>12.0f}')


if __name__ == "__main__":
    main()

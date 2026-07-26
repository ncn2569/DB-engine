"""
Demo chay FULL PIPELINE: SQL text -> physical plan.

    Lexer -> Parser -> Binder -> Planner -> PhysicalOptimizer

Vi chua co storage that, catalog + statistics duoc mock bang dict ngay trong file
nay (chi can SO LIEU, khong can du lieu dong nao).

Chay:  python pipeline.py    (tu thu muc d:\\DB-engine)

Xem docs/PIPELINE.md de biet kien truc va cai con thieu.
"""

from src.common.interface import (
    ColsInfo,
    ColsStatistic,
    SangCataLogReader,
    TableInfo,
    TableStatistic,
)
from src.parser.binder import Binder
from src.parser.lexer import Lexer
from src.parser.parser import Parser
from src.parser.physicalnode import PhysicalPlan
from src.parser.physical_optimizer import PhysicalOptimizer
from src.parser.planner import Planner
from src.parser.logical_optimizer import LoigcalOptimizer

# ============================ catalog mock ============================
def build_catalog(with_index: bool) -> SangCataLogReader:
    """Schema: users(uid, age), orders(oid, buyer). Join users.uid = orders.buyer."""
    users_cols = [
        ColsInfo(id=1, table_id=1, feature="uid", column_type="int", nullable=False),
        ColsInfo(id=2, table_id=1, feature="age", column_type="int", nullable=False),
    ]
    orders_cols = [
        ColsInfo(id=1, table_id=2, feature="oid",   column_type="int", nullable=False),
        ColsInfo(id=2, table_id=2, feature="buyer", column_type="int", nullable=False),
    ]
    schema = {"tables": {
        "users":  TableInfo(table_id=1, columns=users_cols,  primary_key="uid"),
        "orders": TableInfo(table_id=2, columns=orders_cols, primary_key="oid"),
    }}
    stats = {
        1: TableStatistic(
            table_id=1, num_rows=20000,
            indexed_cols=frozenset({1}) if with_index else frozenset(),   # index tren uid
            cols=[ColsStatistic(V=20000, col_id=1, col_name="uid"),
                  ColsStatistic(V=80,    col_id=2, col_name="age")],
        ),
        2: TableStatistic(
            table_id=2, num_rows=20000,
            indexed_cols=frozenset({2}) if with_index else frozenset(),   # index tren buyer
            cols=[ColsStatistic(V=20000, col_id=1, col_name="oid"),
                  ColsStatistic(V=10000, col_id=2, col_name="buyer")],
        ),
    }
    return SangCataLogReader(schema, stats)


# ============================ in cay plan ============================
def show_logical(node, indent=0):
    print("    " * indent + type(node).__name__)
    for attr in ("left", "right", "child"):
        c = getattr(node, attr, None)
        if c is not None and hasattr(c, "__dataclass_fields__"):
            show_logical(c, indent + 1)


def show_physical(plan: PhysicalPlan, indent=0):
    print("    " * indent + f"{plan.typ:<12} cost={plan.est_cost:>8.0f}  "
          f"card={plan.est_cardinality:>8.0f}  order={plan.order}")
    for attr in ("left", "right", "child"):
        c = getattr(plan, attr, None)
        if isinstance(c, PhysicalPlan):
            show_physical(c, indent + 1)


# ============================ chay 1 cau ============================
def run(sql: str, with_index: bool, note: str):
    catalog = build_catalog(with_index)

    tokens = Lexer(sql).tokenize()
    ast = Parser(tokens).parse()
    bound = Binder(catalog).bind(ast)
    logical = Planner().create_plan(bound)
    logic_plan = LoigcalOptimizer(catalog).optimize(logical)
    physical = PhysicalOptimizer(catalog).optimize(logic_plan)

    print("=" * 68)
    print(f"SQL : {sql.strip()}")
    print(f"NOTE: {note}")
    print("-" * 68)
    print("LOGICAL PLAN:")
    show_logical(logical)
    print("\nPHYSICAL PLAN:")
    show_physical(physical)
    print()


if __name__ == "__main__":
    SCAN = "SELECT users.uid FROM users WHERE users.uid = 5"
    JOIN = "SELECT users.uid, orders.oid FROM users JOIN orders ON users.uid = orders.buyer"
    JOIN_WHERE = (
        "SELECT users.uid, orders.oid FROM users JOIN orders "
        "ON users.uid = orders.buyer WHERE users.age = 30"
    )

    # Base case: chon access path theo predicate + index.
    run(SCAN, with_index=True,  note="uid=5, uid CO index -> INDEX scan (re hon, card=1)")
    run(SCAN, with_index=False, note="uid=5, KHONG index -> SEQUENTIAL scan")

    # Join: chon thuat toan join theo cost (thu tu join giu nguyen).
    run(JOIN, with_index=False, note="Join thuan -> chon thuat toan join re nhat theo cost")

    # Predicate pushdown: WHERE don-bang duoc day xuong scan -> giam so dong vao join.
    run(JOIN_WHERE, with_index=True,
        note="WHERE age=30 day xuong scan users (card 20000->250) -> join re di")

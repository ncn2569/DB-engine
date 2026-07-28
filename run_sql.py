"""
Chay FULL PIPELINE tren storage THAT:
    SQL -> Lexer -> Parser -> Binder -> Planner -> LogicalOpt -> PhysicalOpt
        -> ExecutorAdapter -> ExecutionEngine (storage that)

Statistics la FAKE: storage chua cung cap num_rows/V. So lieu bia chi
anh huong VIEC CHON PLAN, khong anh huong tinh dung cua ket qua.
"""

import os
import sys

# ---- Buoc 1: import path. Phai chay TRUOC moi import cua 2 phia. ----
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)  # cho "src.parser..."   (phia minh)
sys.path.insert(0, os.path.join(ROOT, "src"))  # cho "storage/executor" (phia ban)

from storage.engine import StorageEngine  # noqa: E402
from storage.record.schema import Column, ColumnType, Schema  # noqa: E402
from executor.execution_engine import ExecutionEngine  # noqa: E402
from executor.executor_context import ExecutorContext  # noqa: E402
from executor.executor_factory import InsertPlanNode, ValuesPlanNode  # noqa: E402
from executor.executor_adapter import ExecutorAdapter  # noqa: E402

from src.common.interface import (  # noqa: E402
    ColsInfo,
    ColsStatistic,
    SangCataLogReader,
    TableInfo,
    TableStatistic,
)
from src.parser.binder import Binder  # noqa: E402
from src.parser.lexer import Lexer  # noqa: E402
from src.parser.logical_optimizer import LoigcalOptimizer  # noqa: E402
from src.parser.parser import Parser  # noqa: E402
from src.parser.physical_optimizer import PhysicalOptimizer  # noqa: E402
from src.parser.planner import Planner  # noqa: E402

DB_FILE = "run_sql.db"

# schema của storage
CUSTOMERS_SCHEMA = Schema(
    [
        Column("id", ColumnType.INTEGER, nullable=False),
        Column("full_name", ColumnType.VARCHAR, nullable=False, max_length=100),
        Column("age", ColumnType.INTEGER, nullable=True),
    ]
)
ORDERS_SCHEMA = Schema(
    [
        Column("order_id", ColumnType.INTEGER, nullable=False),
        Column("customer_id", ColumnType.INTEGER, nullable=False),
        Column("total", ColumnType.FLOAT, nullable=True),
    ]
)


# schema của nguyên vì lúc đầu không chốt nên mỗi đứa hiện thực 1 cái bây giờ ghép vào thì hơi lâu
CUSTOMERS_COLS = [
    ColsInfo(id=1, table_id=1, feature="id", column_type="int", nullable=False),
    ColsInfo(
        id=2, table_id=1, feature="full_name", column_type="varchar", nullable=False
    ),
    ColsInfo(id=3, table_id=1, feature="age", column_type="int", nullable=True),
]
ORDERS_COLS = [
    ColsInfo(id=1, table_id=2, feature="order_id", column_type="int", nullable=False),
    ColsInfo(
        id=2, table_id=2, feature="customer_id", column_type="int", nullable=False
    ),
    ColsInfo(id=3, table_id=2, feature="total", column_type="float", nullable=True),
]


def build_catalog() -> SangCataLogReader:
    """Catalog cho binder/optimizer. Schema khop that, statistics thi FAKE."""
    db_schema = {
        "tables": {
            "customers": TableInfo(
                table_id=1, columns=CUSTOMERS_COLS, primary_key="id"
            ),
            "orders": TableInfo(
                table_id=2, columns=ORDERS_COLS, primary_key="order_id"
            ),
        }
    }

    stats = {
        1: TableStatistic(
            1,
            num_rows=3,
            indexed_cols=frozenset(),  # để ý
            cols=[
                ColsStatistic(V=3, col_id=1, col_name="id"),
                ColsStatistic(V=3, col_id=2, col_name="full_name"),
                ColsStatistic(V=3, col_id=3, col_name="age"),
            ],
        ),
        2: TableStatistic(
            2,
            num_rows=4,
            indexed_cols=frozenset(),
            cols=[
                ColsStatistic(V=4, col_id=1, col_name="order_id"),
                ColsStatistic(V=3, col_id=2, col_name="customer_id"),
                ColsStatistic(V=4, col_id=3, col_name="total"),
            ],
        ),
    }
    return SangCataLogReader(db_schema, stats)


def setup_data(engine: ExecutionEngine, storage: StorageEngine) -> None:
    """nap data mau (DDL goi thang storage, giong test.py)."""
    storage.create_table("customers", CUSTOMERS_SCHEMA)
    storage.create_table("orders", ORDERS_SCHEMA)

    engine.execute(
        InsertPlanNode(
            table_name="customers",
            child=ValuesPlanNode(
                rows=[
                    [1, "Nguyen Minh An", 28],
                    [2, "Tran Thu Binh", 34],
                    [3, "Le Van Cuong", 22],
                ],
                schema=CUSTOMERS_SCHEMA,
            ),
        )
    )
    engine.execute(
        InsertPlanNode(
            table_name="orders",
            child=ValuesPlanNode(
                rows=[
                    [101, 1, 150000.0],
                    [102, 2, 300000.0],
                    [103, 1, 90000.0],
                    [104, 3, 200000.0],
                ],
                schema=ORDERS_SCHEMA,
            ),
        )
    )


def run_sql(
    sql: str, catalog, adapter: ExecutorAdapter, engine: ExecutionEngine
) -> None:
    tokens = Lexer(sql).tokenize()
    ast = Parser(tokens).parse()
    bound = Binder(catalog).bind(ast)
    logical = Planner().create_plan(bound)
    logical_optim = LoigcalOptimizer(catalog).optimize(logical)
    physical = PhysicalOptimizer(catalog).optimize(logical_optim)
    # print(physical)
    plan_node = adapter.convert(physical)
    # print(plan_node)
    result = engine.execute(plan_node)

    print("=" * 60)
    print("SQL     :", sql)
    print("Physical:", physical.typ)
    print("columns :", result.column_names)
    for row in result:
        print("  ", row)
    print()


def main() -> None:
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)  # xoa db cu, tranh loi "table da ton tai"

    with StorageEngine(DB_FILE) as storage:
        engine = ExecutionEngine(ExecutorContext(storage))
        setup_data(engine, storage)

        string_sql2 = """
        SELECT *
        FROM customers
        where customers.id = (
        SELECT orders.customer_id
        FROM orders
        )
        """

        catalog = build_catalog()
        adapter = ExecutorAdapter(
            table_names={1: "customers", 2: "orders"},
            table_schemas={1: CUSTOMERS_SCHEMA, 2: ORDERS_SCHEMA},
        )

        string_sql = """
        SELECT *
        FROM customers
        JOIN orders ON customers.id = orders.customer_id
        where customers.id = 2
        """

        run_sql(string_sql, catalog, adapter, engine)


if __name__ == "__main__":
    main()

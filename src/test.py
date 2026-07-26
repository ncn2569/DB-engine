import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__),"src"))
from storage.engine import StorageEngine
from storage.record.schema import Schema, Column, ColumnType

from executor.executor_context import ExecutorContext
from executor.execution_engine import ExecutionEngine
from executor.expression.expression_evaluator import (
    ColumnRefExpression,
    LiteralExpression,
    ComparisonExpression,
)

from executor.executor_factory import (
    SeqScanPlanNode,
    IndexScanPlanNode,
    FilterPlanNode,
    ProjectionPlanNode,
    NestedLoopJoinPlanNode,
    ValuesPlanNode,
    InsertPlanNode,
    UpdatePlanNode,
    DeletePlanNode,
)


DB_FILE = "test_full_flow.db"


def print_result(title: str, result) -> None:
    print(f"\n--- {title} ---")
    print("columns:", result.column_names)
    if result.affected_rows is not None:
        print("affected_rows:", result.affected_rows)
    for row in result:
        print(row)


def main() -> None:
    # File db cũ (nếu có từ lần chạy trước) phải xoá trước, vì DiskManager sẽ
    # mở lại catalog cũ trong file cũ -> table "customers" sẽ báo đã tồn tại.
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)

    with StorageEngine(DB_FILE) as storage_engine:
        context = ExecutorContext(storage_engine)
        engine = ExecutionEngine(context)

        # ==================================================================
        # CREATE TABLE customers (id, full_name, age, city)
        # CREATE TABLE orders (order_id, customer_id, total, is_paid)
        #
        # CREATE TABLE là thao tác DDL, thuộc về Catalog chứ không phải 1
        # bước trong query plan (không có CreateTablePlanNode) - executor
        # layer chỉ lo SELECT/INSERT/UPDATE/DELETE, nên gọi thẳng
        # storage_engine.create_table() ở đây.
        # ==================================================================
        customers_schema = Schema([
            Column("id", ColumnType.INTEGER, nullable=False),
            Column("full_name", ColumnType.VARCHAR, nullable=False, max_length=100),
            Column("age", ColumnType.INTEGER, nullable=True),
            Column("city", ColumnType.VARCHAR, nullable=True, max_length=50),
        ])
        storage_engine.create_table("customers", customers_schema)

        orders_schema = Schema([
            Column("order_id", ColumnType.INTEGER, nullable=False),
            Column("customer_id", ColumnType.INTEGER, nullable=False),
            Column("total", ColumnType.FLOAT, nullable=True),
            Column("is_paid", ColumnType.BOOLEAN, nullable=True),
        ])
        storage_engine.create_table("orders", orders_schema)

        print("Đã tạo xong 2 table:", storage_engine.list_tables())

        # (thêm) CREATE INDEX trên customers(id) - để test IndexScanExecutor
        # bên dưới. Cũng là DDL nên gọi thẳng storage_engine, không qua plan.
        storage_engine.create_index("idx_customers_id", "customers", ["id"])

        # ==================================================================
        # INSERT INTO customers (id, full_name, age, city) VALUES (...)
        # x3, qua đúng luồng executor: ValuesPlanNode -> InsertPlanNode
        # ==================================================================
        insert_customers_plan = InsertPlanNode(
            table_name="customers",
            child=ValuesPlanNode(
                rows=[
                    [1, "Nguyen Minh An", 28, "Ho Chi Minh"],
                    [2, "Tran Thu Binh", 34, "Ha Noi"],
                    [3, "Le Van Cuong", 22, "Da Nang"],
                ],
                schema=customers_schema,
            ),
        )
        result = engine.execute(insert_customers_plan)
        print_result("INSERT INTO customers", result)

        # ==================================================================
        # INSERT INTO orders (order_id, customer_id, total, is_paid)
        # VALUES (...) x4
        # ==================================================================
        insert_orders_plan = InsertPlanNode(
            table_name="orders",
            child=ValuesPlanNode(
                rows=[
                    [101, 1, 150000.0, True],
                    [102, 2, 300000.0, False],
                    [103, 1, 90000.0, True],
                    [104, 3, 200000.0, True],
                ],
                schema=orders_schema,
            ),
        )
        result = engine.execute(insert_orders_plan)
        print_result("INSERT INTO orders", result)

        # ==================================================================
        # SELECT * FROM customers
        # (SeqScanExecutor, không predicate)
        # ==================================================================
        result = engine.execute(SeqScanPlanNode(table_name="customers"))
        print_result("SELECT * FROM customers", result)

        # ==================================================================
        # SELECT * FROM customers WHERE age > 25
        # (SeqScanExecutor, predicate pushdown ngay trong scan)
        # ==================================================================
        plan = SeqScanPlanNode(
            table_name="customers",
            predicate=ComparisonExpression(ColumnRefExpression("age"), ">", LiteralExpression(25)),
        )
        result = engine.execute(plan)
        print_result("SELECT * FROM customers WHERE age > 25", result)

        # ==================================================================
        # SELECT id FROM customers WHERE id = 1
        # (IndexScanExecutor - dùng idx_customers_id, range 1 điểm [1, 1])
        # ==================================================================
        plan = IndexScanPlanNode(
            index_name="idx_customers_id",
            start_key_values=[1],
            end_key_values=[1],
        )
        result = engine.execute(plan)
        print_result("SELECT * FROM customers WHERE id = 1 (qua index scan)", result)

        # ==================================================================
        # SELECT full_name, city FROM customers
        # (ProjectionExecutor bọc ngoài SeqScanExecutor)
        # ==================================================================
        projection_schema = Schema([
            Column("full_name", ColumnType.VARCHAR, nullable=False, max_length=100),
            Column("city", ColumnType.VARCHAR, nullable=True, max_length=50),
        ])
        plan = ProjectionPlanNode(
            child=SeqScanPlanNode(table_name="customers"),
            expressions=[ColumnRefExpression("full_name"), ColumnRefExpression("city")],
            output_schema=projection_schema,
        )
        result = engine.execute(plan)
        print_result("SELECT full_name, city FROM customers", result)

        # ==================================================================
        # SELECT * FROM customers JOIN orders ON customers.id = orders.customer_id
        # (NestedLoopJoinExecutor - 2 bảng không đụng tên cột nên khỏi cần alias)
        # ==================================================================
        join_output_schema = Schema(customers_schema.columns + orders_schema.columns)
        join_plan = NestedLoopJoinPlanNode(
            left=SeqScanPlanNode(table_name="customers"),
            right=SeqScanPlanNode(table_name="orders"),
            predicate=ComparisonExpression(
                ColumnRefExpression("id"), "=", ColumnRefExpression("customer_id"),
            ),
            output_schema=join_output_schema,
        )
        result = engine.execute(join_plan)
        print_result("customers JOIN orders ON customers.id = orders.customer_id", result)

        # (thêm) SELECT full_name, order_id, total FROM (join ở trên)
        # -> minh hoạ Projection đứng SAU Join trong cùng 1 cây plan.
        join_projection_schema = Schema([
            Column("full_name", ColumnType.VARCHAR, nullable=False, max_length=100),
            Column("order_id", ColumnType.INTEGER, nullable=False),
            Column("total", ColumnType.FLOAT, nullable=True),
        ])
        plan = ProjectionPlanNode(
            child=FilterPlanNode(
                child=join_plan,
                predicate=ComparisonExpression(
                    ColumnRefExpression("is_paid"), "=", LiteralExpression(True),
                ),
            ),
            expressions=[
                ColumnRefExpression("full_name"),
                ColumnRefExpression("order_id"),
                ColumnRefExpression("total"),
            ],
            output_schema=join_projection_schema,
        )
        result = engine.execute(plan)
        print_result("Join + Filter (is_paid=TRUE) + Projection", result)

        # ==================================================================
        # UPDATE orders SET is_paid = TRUE WHERE order_id = 102
        # (UpdateExecutor: child = SeqScan trên chính table "orders")
        # ==================================================================
        update_plan = UpdatePlanNode(
            table_name="orders",
            child=SeqScanPlanNode(
                table_name="orders",
                predicate=ComparisonExpression(
                    ColumnRefExpression("order_id"), "=", LiteralExpression(102),
                ),
            ),
            assignments={"is_paid": LiteralExpression(True)},
        )
        result = engine.execute(update_plan)
        print_result("UPDATE orders SET is_paid = TRUE WHERE order_id = 102", result)

        result = engine.execute(SeqScanPlanNode(table_name="orders"))
        print_result("SELECT * FROM orders (sau update)", result)

        # ==================================================================
        # DELETE FROM orders WHERE is_paid = FALSE
        # (DeleteExecutor: child = SeqScan trên chính table "orders")
        # ==================================================================
        delete_plan = DeletePlanNode(
            table_name="orders",
            child=SeqScanPlanNode(
                table_name="orders",
                predicate=ComparisonExpression(
                    ColumnRefExpression("is_paid"), "=", LiteralExpression(False),
                ),
            ),
        )
        result = engine.execute(delete_plan)
        print_result("DELETE FROM orders WHERE is_paid = FALSE", result)

        result = engine.execute(SeqScanPlanNode(table_name="orders"))
        print_result("SELECT * FROM orders (sau delete)", result)

        # ==================================================================
        # UPDATE customers
        # SET age = 35,
        #     city = 'Hai Phong'
        # WHERE id = 2;
        # ==================================================================
        update_customers_plan = UpdatePlanNode(
            table_name="customers",
            child=SeqScanPlanNode(
                table_name="customers",
                predicate=ComparisonExpression(
                    ColumnRefExpression("id"), "=", LiteralExpression(2),
                ),
            ),
            assignments={
                "age": LiteralExpression(35),
                "city": LiteralExpression("Hai Phong"),
            },
        )
        result = engine.execute(update_customers_plan)
        print_result(
            "UPDATE customers SET age = 35, city = 'Hai Phong' WHERE id = 2",
            result,
        )

        # ==================================================================
        # DELETE FROM orders
        # WHERE order_id = 104;
        # ==================================================================
        delete_order_plan = DeletePlanNode(
            table_name="orders",
            child=SeqScanPlanNode(
                table_name="orders",
                predicate=ComparisonExpression(
                    ColumnRefExpression("order_id"), "=", LiteralExpression(104),
                ),
            ),
        )
        result = engine.execute(delete_order_plan)
        print_result("DELETE FROM orders WHERE order_id = 104", result)

        # ==================================================================
        # SELECT *
        # FROM customers;
        # ==================================================================
        result = engine.execute(SeqScanPlanNode(table_name="customers"))
        print_result("SELECT * FROM customers (sau update)", result)

        # ==================================================================
        # SELECT id, full_name
        # FROM customers;
        # ==================================================================
        customer_name_schema = Schema([
            Column("id", ColumnType.INTEGER, nullable=False),
            Column("full_name", ColumnType.VARCHAR, nullable=False, max_length=100),
        ])
        plan = ProjectionPlanNode(
            child=SeqScanPlanNode(table_name="customers"),
            expressions=[
                ColumnRefExpression("id"),
                ColumnRefExpression("full_name"),
            ],
            output_schema=customer_name_schema,
        )
        result = engine.execute(plan)
        print_result("SELECT id, full_name FROM customers", result)

        # ==================================================================
        # SELECT id, full_name, age
        # FROM customers
        # WHERE age >= 25;
        # ==================================================================
        customer_age_schema = Schema([
            Column("id", ColumnType.INTEGER, nullable=False),
            Column("full_name", ColumnType.VARCHAR, nullable=False, max_length=100),
            Column("age", ColumnType.INTEGER, nullable=True),
        ])
        plan = ProjectionPlanNode(
            child=SeqScanPlanNode(
                table_name="customers",
                predicate=ComparisonExpression(
                    ColumnRefExpression("age"), ">=", LiteralExpression(25),
                ),
            ),
            expressions=[
                ColumnRefExpression("id"),
                ColumnRefExpression("full_name"),
                ColumnRefExpression("age"),
            ],
            output_schema=customer_age_schema,
        )
        result = engine.execute(plan)
        print_result(
            "SELECT id, full_name, age FROM customers WHERE age >= 25",
            result,
        )

        # ==================================================================
        # SELECT c.id, c.full_name, o.order_id, o.total
        # FROM customers AS c
        # JOIN orders AS o ON c.id = o.customer_id;
        #
        # Expression hiện tham chiếu tên cột đã bind, nên alias c/o chỉ còn
        # ý nghĩa ở câu SQL gốc và không xuất hiện trong physical plan.
        # ==================================================================
        customer_order_schema = Schema([
            Column("id", ColumnType.INTEGER, nullable=False),
            Column("full_name", ColumnType.VARCHAR, nullable=False, max_length=100),
            Column("order_id", ColumnType.INTEGER, nullable=False),
            Column("total", ColumnType.FLOAT, nullable=True),
        ])
        plan = ProjectionPlanNode(
            child=join_plan,
            expressions=[
                ColumnRefExpression("id"),
                ColumnRefExpression("full_name"),
                ColumnRefExpression("order_id"),
                ColumnRefExpression("total"),
            ],
            output_schema=customer_order_schema,
        )
        result = engine.execute(plan)
        print_result(
            "SELECT c.id, c.full_name, o.order_id, o.total "
            "FROM customers c JOIN orders o ON c.id = o.customer_id",
            result,
        )

        # ==================================================================
        # SELECT c.full_name, o.order_id, o.total
        # FROM customers AS c
        # JOIN orders AS o ON c.id = o.customer_id
        # WHERE o.total >= 100000;
        # ==================================================================
        paid_order_schema = Schema([
            Column("full_name", ColumnType.VARCHAR, nullable=False, max_length=100),
            Column("order_id", ColumnType.INTEGER, nullable=False),
            Column("total", ColumnType.FLOAT, nullable=True),
        ])
        plan = ProjectionPlanNode(
            child=FilterPlanNode(
                child=join_plan,
                predicate=ComparisonExpression(
                    ColumnRefExpression("total"), ">=", LiteralExpression(100000),
                ),
            ),
            expressions=[
                ColumnRefExpression("full_name"),
                ColumnRefExpression("order_id"),
                ColumnRefExpression("total"),
            ],
            output_schema=paid_order_schema,
        )
        result = engine.execute(plan)
        print_result(
            "SELECT c.full_name, o.order_id, o.total "
            "FROM customers c JOIN orders o ON c.id = o.customer_id "
            "WHERE o.total >= 100000",
            result,
        )

    print("\nĐã shutdown StorageEngine (flush + đóng file) qua context manager.")


if __name__ == "__main__":
    main()
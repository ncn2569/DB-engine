# FROM->JOIN->WHERE->GROUP BY->HAVING->SELECT->DISTINCT->ORDER BY->LIMIT/OFFSET
# note chưa xử lý được vấn đề bảng ảo, hiện tại đang mặc định scope là data thật từ catalog của db, bị miss case này
import copy
from contextlib import contextmanager

from src.common.interface import ColsInfo, ICataLogReader, TableInfo

from .boundnode import (
    BoundBinaryExp,
    BoundColumnsRef,
    BoundExp,
    BoundJoin,
    BoundLiteral,
    BoundSelectStmt,
    BoundSubquery,
    BoundTableRef,
    BoundStmt,
)
from .sql_ast import (
    BinaryExp,
    Bool,
    ColumnsRef,
    Exp,
    Identifier,
    JoinExp,
    Number,
    SelectStmt,
    Star,
    Stmt,
    String,
    TableRef,
    Subquery,
)


class BindingException(Exception):
    """Lỗi khi binding"""

    pass


class Binder:
    def __init__(self, catalog: ICataLogReader):
        self.catalog = catalog
        self.current_scope: dict[str, TableInfo] = {}
        self.old_scope: list[dict[str, TableInfo]] = []

    def bind(self, stmt: Stmt) -> BoundStmt:
        return self.bind_select(stmt)

    def bind_select(self, stmt: SelectStmt) -> BoundSelectStmt:
        bound_table, scope = self.bind_table(stmt.table)

        with self.enter_scope(scope):
            bound_where = None
            if stmt.where:
                bound_where = self.bind_expression(stmt.where)
                if bound_where.data_type != "bool":
                    raise BindingException

            bound_columns = []
            for col in stmt.columns:
                if isinstance(col, Star):
                    for table_info in self.current_scope.values():
                        for cols in table_info.columns:
                            bound_columns.append(
                                BoundColumnsRef(cols.column_type, cols.feature, cols)
                            )
                else:
                    bound_col = self.bind_expression(col)
                    bound_columns.append(bound_col)

        return BoundSelectStmt(bound_table, bound_columns, bound_where)

    def bind_table(self, table: Exp) -> tuple[any, dict[str, TableInfo]]:

        if isinstance(table, Identifier):
            return self._bind_base_table(table.value)
        elif isinstance(table, TableRef):
            return self._bind_base_table(table.table_name)
        elif isinstance(table, JoinExp):
            return self._bind_join(table)
        raise BindingException

    def bind_expression(self, exp: Exp) -> BoundExp:
        if isinstance(exp, Identifier):
            return self._resolve_name(exp.value, exp.table)

        elif isinstance(exp, ColumnsRef):
            return self._resolve_name(exp.column_name)

        elif isinstance(exp, Number):
            if "." in exp.value:
                return BoundLiteral(data_type="float", value=float(exp.value))
            return BoundLiteral(data_type="int", value=int(exp.value))

        elif isinstance(exp, String):
            return BoundLiteral(data_type="str", value=exp.value)

        elif isinstance(exp, Bool):
            return BoundLiteral(data_type="bool", value=exp.value.lower() == "true")

        elif isinstance(exp, BinaryExp):
            return self._bind_binary(exp)

        elif isinstance(exp, Subquery):
            """
            handle trước ví dụ scalar subquery
            """
            bound_sub = self.bind_select(exp.select)
            if len(bound_sub.columns) != 1:
                raise BindingException  # phải trả đúng một cột
            return BoundSubquery(
                data_type=bound_sub.columns[0].data_type, query=bound_sub
            )
        raise BindingException

    @contextmanager
    def enter_scope(self, new_scope):
        self.old_scope.append(self.current_scope)
        self.current_scope = new_scope
        try:
            yield
        finally:
            self.current_scope = self.old_scope.pop() if self.old_scope else {}

    def _find_column_in_scope(
        self, scope: dict[str, TableInfo], col_name: str, qualifier: str | None = None
    ) -> ColsInfo | None:
        if not scope:
            return None
        if qualifier is not None:
            table_info = scope.get(qualifier)
            if table_info is None:
                return None
            for col in table_info.columns:
                if col_name == col.feature:
                    return col
            raise BindingException
        found = None
        for table_info in scope.values():
            for col in table_info.columns:
                if col.feature == col_name:
                    if found is not None:
                        raise BindingException
                    found = col
        return found

    def _resolve_name(self, name: str, qualifier: str | None = None) -> BoundColumnsRef:
        col = self._find_column_in_scope(self.current_scope, name, qualifier)
        if col:
            return BoundColumnsRef(col.column_type, col.feature, col, correlate_depth=0)
        depth = 1
        for parent_scope in reversed(self.old_scope):
            col = self._find_column_in_scope(parent_scope, name, qualifier)
            if col:
                return BoundColumnsRef(
                    col.column_type, col.feature, col, correlate_depth=depth
                )
            depth += 1

        raise BindingException

    def _bind_binary(self, exp: Exp) -> BoundBinaryExp:
        left = self.bind_expression(exp.left)
        right = self.bind_expression(exp.right)

        if exp.op in {">", "<", ">=", "<=", "!=", "="}:
            types = {"int", "float", "str", "date"}
            if left.data_type not in types or right.data_type not in types:
                raise BindingException

            return BoundBinaryExp(data_type="bool", op=exp.op, left=left, right=right)

        elif exp.op in {"+", "-", "*", "/"}:
            types = {"int", "float"}
            if left.data_type not in types or right.data_type not in types:
                raise BindingException
            res_type = left.data_type if left.data_type == right.data_type else "float"
            return BoundBinaryExp(data_type=res_type, op=exp.op, left=left, right=right)

        elif exp.op in {"AND"}:
            return BoundBinaryExp(
                data_type=left.data_type, op=exp.op, left=left, right=right
            )

        raise BindingException

    def _bind_join(self, table: JoinExp):
        bound_left, left_scope = self.bind_table(table.left)
        bound_right, right_scope = self.bind_table(table.right)
        combined_scope = {**left_scope, **right_scope}
        with self.enter_scope(combined_scope):
            bound_cond = self.bind_expression(table.condition)
            if bound_cond.data_type != "bool":
                raise BindingException
        return BoundJoin(bound_left, bound_right, bound_cond), combined_scope

    def _bind_base_table(self, table_name: str):
        if not self.catalog.table_exist(table_name):
            raise BindingException
        table_info = self.catalog.get_table_info(table_name)
        return BoundTableRef(table_name, table_info), {table_name: table_info}

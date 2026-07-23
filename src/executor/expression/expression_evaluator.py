from storage.record.tuple import Tuple


class Expression:
    def evaluate(self, tup: Tuple):
        raise NotImplementedError


class ColumnRefExpression(Expression):
    def __init__(self, column_name: str):
        self.column_name = column_name

    def evaluate(self, tup: Tuple):
        return tup.get_value(self.column_name)

    def __repr__(self) -> str:
        return f"ColumnRefExpression({self.column_name})"


class LiteralExpression(Expression):
    def __init__(self, value):
        self.value = value

    def evaluate(self, tup: Tuple):
        return self.value

    def __repr__(self) -> str:
        return f"LiteralExpression({self.value!r})"


class ComparisonExpression(Expression):
    _OPS = {
        "=": lambda a, b: a == b,
        "!=": lambda a, b: a != b,
        "<": lambda a, b: a < b,
        "<=": lambda a, b: a <= b,
        ">": lambda a, b: a > b,
        ">=": lambda a, b: a >= b,
    }

    def __init__(self, left: Expression, op: str, right: Expression):
        if op not in self._OPS:
            raise ValueError(f"Toán tử so sánh không hỗ trợ: '{op}'.")
        self.left = left
        self.op = op
        self.right = right

    def evaluate(self, tup: Tuple):
        left_value = self.left.evaluate(tup)
        right_value = self.right.evaluate(tup)

        if left_value is None or right_value is None:
            return False

        return self._OPS[self.op](left_value, right_value)

    def __repr__(self) -> str:
        return f"ComparisonExpression({self.left!r} {self.op} {self.right!r})"


class LogicExpression(Expression):
    def __init__(self, left: Expression, op: str, right: Expression = None):
        op = op.upper()
        if op not in ("AND", "OR", "NOT"):
            raise ValueError(f"Toán tử logic không hỗ trợ: '{op}'.")
        if op == "NOT" and right is not None:
            raise ValueError("NOT chỉ nhận 1 vế (left), right phải để None.")
        if op != "NOT" and right is None:
            raise ValueError(f"'{op}' cần đủ 2 vế (left và right).")

        self.left = left
        self.op = op
        self.right = right

    def evaluate(self, tup: Tuple):
        if self.op == "NOT":
            return not bool(self.left.evaluate(tup))

        left_value = bool(self.left.evaluate(tup))
        if self.op == "AND" and not left_value:
            return False
        if self.op == "OR" and left_value:
            return True

        return bool(self.right.evaluate(tup))

    def __repr__(self) -> str:
        if self.op == "NOT":
            return f"LogicExpression(NOT {self.left!r})"
        return f"LogicExpression({self.left!r} {self.op} {self.right!r})"


class ExpressionEvaluator:
    @staticmethod
    def evaluate(expression: Expression, tup: Tuple):
        if expression is None:
            return None
        return expression.evaluate(tup)

    @staticmethod
    def evaluate_predicate(expression: Expression, tup: Tuple) -> bool:
        if expression is None:
            return True
        return bool(expression.evaluate(tup))

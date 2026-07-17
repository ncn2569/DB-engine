"""
schema.py
Định nghĩa cấu trúc (schema) của 1 table: danh sách cột, kiểu dữ liệu,
tên cột, và cột nào cho phép NULL. Serializer sẽ dựa vào Schema để biết
cách encode/decode 1 Tuple thành bytes và ngược lại.
"""

from enum import Enum


class ColumnType(Enum):
    """
    Các kiểu dữ liệu được hỗ trợ.
    is_fixed_length=True nghĩa là kích thước cố định, có thể tính offset trực tiếp
    trong vùng fixed-length của record (giống C struct).
    is_fixed_length=False (VARCHAR) nghĩa là dữ liệu có độ dài thay đổi, sẽ được
    lưu ở vùng variable-length riêng, còn vùng fixed chỉ giữ (offset, length).
    """
    INTEGER = "INTEGER"    # 4 byte, signed int
    BIGINT = "BIGINT"      # 8 byte, signed int
    FLOAT = "FLOAT"        # 8 byte, double precision
    BOOLEAN = "BOOLEAN"    # 1 byte
    VARCHAR = "VARCHAR"    # độ dài thay đổi, lưu bằng UTF-8

    @property
    def fixed_size(self) -> int:
        """Kích thước cố định (byte) của kiểu này trong vùng fixed-length.
        Với VARCHAR, đây là kích thước của (offset, length) placeholder, không phải
        kích thước dữ liệu thật."""
        sizes = {
            ColumnType.INTEGER: 4,
            ColumnType.BIGINT: 8,
            ColumnType.FLOAT: 8,
            ColumnType.BOOLEAN: 1,
            ColumnType.VARCHAR: 8,  # 4 byte offset + 4 byte length, trỏ vào vùng variable
        }
        return sizes[self]

    @property
    def is_fixed_length(self) -> bool:
        return self != ColumnType.VARCHAR


class Column:
    """
    Attributes:
        name (str): tên cột.
        column_type (ColumnType): kiểu dữ liệu.
        nullable (bool): cột có cho phép giá trị NULL hay không.
        max_length (int | None): độ dài tối đa (chỉ có ý nghĩa với VARCHAR,
                                  dùng để validate, không ảnh hưởng tới việc lưu trữ
                                  vì VARCHAR luôn lưu variable-length thật sự).
    """

    def __init__(
        self,
        name: str,
        column_type: ColumnType,
        nullable: bool = True,
        max_length: int = None,
    ):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Tên column phải là chuỗi không rỗng.")

        if not isinstance(column_type, ColumnType):
            raise TypeError(
                f"column_type của '{name}' phải là ColumnType, "
                f"nhận được {type(column_type).__name__}."
            )

        if not isinstance(nullable, bool):
            raise TypeError(
                f"nullable của column '{name}' phải là bool."
            )

        if column_type == ColumnType.VARCHAR:
            if max_length is not None:
                if type(max_length) is not int or max_length <= 0:
                    raise ValueError(
                        f"max_length của VARCHAR '{name}' "
                        f"phải là số nguyên dương."
                    )
        elif max_length is not None:
            raise ValueError(
                f"max_length chỉ được sử dụng với VARCHAR, "
                f"nhưng column '{name}' có kiểu {column_type.value}."
            )

        self.name = name.strip()
        self.column_type = column_type
        self.nullable = nullable
        self.max_length = max_length
        def __repr__(self) -> str:
            return f"Column({self.name}, {self.column_type.value}, nullable={self.nullable})"


class Schema:
    """
    Attributes:
        columns (list[Column]): danh sách cột theo đúng thứ tự vật lý trong record.
        column_name_to_index (dict): tra cứu nhanh index của cột theo tên.
    """

    def __init__(self, columns: list[Column]):
        if not isinstance(columns, list) or not columns:
            raise ValueError(
                "Schema phải có ít nhất một column."
            )

        for column in columns:
            if not isinstance(column, Column):
                raise TypeError(
                    "Mọi phần tử trong columns phải là đối tượng Column."
                )

        column_names = [column.name for column in columns]

        if len(column_names) != len(set(column_names)):
            duplicate_names = {
                name
                for name in column_names
                if column_names.count(name) > 1
            }

            raise ValueError(
                f"Schema có tên column bị trùng: "
                f"{sorted(duplicate_names)}."
            )

        self.columns = columns
        self.column_name_to_index = {
            column.name: index
            for index, column in enumerate(columns)
        }
    def get_column(self, index: int) -> Column:
        return self.columns[index]

    def get_column_index(self, name: str) -> int:
        if name not in self.column_name_to_index:
            raise KeyError(f"Không tìm thấy cột '{name}' trong schema.")
        return self.column_name_to_index[name]

    def num_columns(self) -> int:
        return len(self.columns)

    def get_fixed_length_column_indices(self) -> list[int]:
        return [i for i, col in enumerate(self.columns) if col.column_type.is_fixed_length]

    def get_variable_length_column_indices(self) -> list[int]:
        return [i for i, col in enumerate(self.columns) if not col.column_type.is_fixed_length]

    def __repr__(self) -> str:
        return f"Schema({self.columns})"
    
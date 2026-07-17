"""
table_metadata.py
Metadata mô tả 1 table đã được tạo trong database: tên, schema, và vị trí
vật lý (first_page_id của TableHeap). Đây là thông tin cần persist xuống
disk để khi restart database, catalog có thể mở lại đúng table cũ mà không
mất dữ liệu.
"""

from storage.record.schema import Schema, Column, ColumnType


class TableMetadata:
    """
    Attributes:
        table_name (str): tên table, duy nhất trong database.
        table_id (int): id nội bộ, duy nhất, dùng làm key tra cứu nhanh trong catalog.
        schema (Schema): schema của table.
        first_page_id (int): page_id của heap page đầu tiên (TableHeap.first_page_id).
    """

    def __init__(self, table_id: int, table_name: str, schema: Schema, first_page_id: int):
        self.table_id = table_id
        self.table_name = table_name
        self.schema = schema
        self.first_page_id = first_page_id

    def to_dict(self) -> dict:
        """Chuyển thành dict để serialize (JSON) khi persist catalog xuống disk."""
        return {
            "table_id": self.table_id,
            "table_name": self.table_name,
            "first_page_id": self.first_page_id,
            "columns": [
                {
                    "name": col.name,
                    "type": col.column_type.value,
                    "nullable": col.nullable,
                    "max_length": col.max_length,
                }
                for col in self.schema.columns
            ],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TableMetadata":
        columns = [
            Column(
                name=col["name"],
                column_type=ColumnType(col["type"]),
                nullable=col["nullable"],
                max_length=col.get("max_length"),
            )
            for col in data["columns"]
        ]
        schema = Schema(columns)
        return cls(
            table_id=data["table_id"],
            table_name=data["table_name"],
            schema=schema,
            first_page_id=data["first_page_id"],
        )

    def __repr__(self) -> str:
        return (
            f"TableMetadata(table_id={self.table_id}, table_name='{self.table_name}', "
            f"first_page_id={self.first_page_id}, columns={len(self.schema.columns)})"
        )
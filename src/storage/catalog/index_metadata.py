"""
index_metadata.py
Metadata mô tả 1 index đã tạo trên 1 table: tên index, table nó thuộc về,
(các) cột được đánh index, và vị trí vật lý (root_page_id của BPlusTree).
"""


class IndexMetadata:
    """
    Attributes:
        index_id (int): id nội bộ, duy nhất.
        index_name (str): tên index, duy nhất trong database.
        table_name (str): tên table mà index này thuộc về.
        key_column_names (list[str]): danh sách tên cột tạo thành khoá index
                                       (hỗ trợ composite key).
        root_page_id (int): page_id của root node trong BPlusTree.
    """

    def __init__(
        self,
        index_id: int,
        index_name: str,
        table_name: str,
        key_column_names: list,
        root_page_id: int,
    ):
        self.index_id = index_id
        self.index_name = index_name
        self.table_name = table_name
        self.key_column_names = key_column_names
        self.root_page_id = root_page_id

    def to_dict(self) -> dict:
        return {
            "index_id": self.index_id,
            "index_name": self.index_name,
            "table_name": self.table_name,
            "key_column_names": self.key_column_names,
            "root_page_id": self.root_page_id,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "IndexMetadata":
        return cls(
            index_id=data["index_id"],
            index_name=data["index_name"],
            table_name=data["table_name"],
            key_column_names=data["key_column_names"],
            root_page_id=data["root_page_id"],
        )

    def __repr__(self) -> str:
        return (
            f"IndexMetadata(index_id={self.index_id}, index_name='{self.index_name}', "
            f"table_name='{self.table_name}', key_columns={self.key_column_names}, "
            f"root_page_id={self.root_page_id})"
        )
"""
API cấp cao, đơn giản cho storage engine.

Scope hiện tại:
    - CREATE TABLE / DROP TABLE / LIST TABLES
    - INSERT / SELECT / UPDATE / DELETE record
    - WHERE dạng equality dict hoặc callable Python

Ví dụ WHERE:
    db.select("users", {"age": 20})
    db.select("users", lambda row: row.get_value("age") >= 18)

Engine chưa parse câu SQL dạng chuỗi. Tất cả thao tác record bên dưới vẫn đi
qua Catalog -> TableHeap -> BufferPoolManager.
"""

from storage.disk.disk_manager import DiskManager
from storage.buffer.buffer_pool_manager import BufferPoolManager
from storage.catalog.catalog import Catalog
from storage.constants import BUFFER_POOL_SIZE
from storage.record.tuple import Tuple
from storage.table.table_iterator import TableIterator


class StorageEngine:
    def __init__(self, db_file_path: str, buffer_pool_size: int = BUFFER_POOL_SIZE):
        self.disk_manager = DiskManager(db_file_path)
        self.buffer_pool_manager = BufferPoolManager(
            self.disk_manager,
            buffer_pool_size,
        )
        self.catalog = Catalog(self.buffer_pool_manager)

    # ------------------------------------------------------------------
    # Table API
    # ------------------------------------------------------------------

    def create_table(self, table_name, schema):
        """Tạo table mới và trả về TableMetadata."""
        return self.catalog.create_table(table_name, schema)

    def drop_table(self, table_name: str) -> None:
        """Xóa table khỏi catalog.

        Lưu ý: Catalog hiện mới xóa metadata, chưa thu hồi các page vật lý.
        Phần thu hồi page sẽ được hoàn thiện ở bước riêng.
        """
        self.catalog.drop_table(table_name)

    def list_tables(self) -> list[str]:
        """Trả về danh sách tên table hiện có."""
        return self.catalog.list_tables()

    def get_table_heap(self, table_name):
        """API tầng thấp, dùng khi cần thao tác trực tiếp bằng RID."""
        return self.catalog.get_table_heap(table_name)

    # ------------------------------------------------------------------
    # Record CRUD API
    # ------------------------------------------------------------------

    def insert(self, table_name: str, values) -> object:
        """Chèn một record và trả về RID.

        ``values`` có thể là list/tuple Python hoặc một đối tượng Tuple. Engine
        luôn tạo lại Tuple theo schema thật của table để tránh ghi record bằng
        nhầm schema.
        """
        table_heap = self.catalog.get_table_heap(table_name)
        raw_values = values.values if isinstance(values, Tuple) else list(values)
        row = Tuple(raw_values, table_heap.schema)
        return table_heap.insert_tuple(row)

    def get(self, table_name: str, rid):
        """Đọc trực tiếp một record theo RID."""
        return self.catalog.get_table_heap(table_name).get_tuple(rid)

    def select(self, table_name: str, where=None) -> list[Tuple]:
        """Đọc các record thỏa điều kiện WHERE.

        ``where`` hỗ trợ:
            - None: lấy toàn bộ record.
            - dict: so sánh bằng, ví dụ {"age": 20, "active": True}.
            - callable: nhận một Tuple và trả về True/False.
        """
        table_heap = self.catalog.get_table_heap(table_name)
        return [
            row
            for row in TableIterator(table_heap)
            if self._matches_where(row, where)
        ]

    def update(self, table_name: str, updates: dict, where=None) -> int:
        """Cập nhật các record thỏa WHERE và trả về số record đã cập nhật.

        ``updates`` là dict tên cột -> giá trị mới. Danh sách record cần sửa
        được chụp trước khi update, vì một update lớn có thể làm RID thay đổi.
        """
        if not isinstance(updates, dict) or not updates:
            raise ValueError("updates phải là dict không rỗng.")

        table_heap = self.catalog.get_table_heap(table_name)
        schema = table_heap.schema
        update_indices = {
            schema.get_column_index(column_name): value
            for column_name, value in updates.items()
        }

        matched_rows = self.select(table_name, where)
        for old_row in matched_rows:
            new_values = list(old_row.values)
            for column_index, value in update_indices.items():
                new_values[column_index] = value

            new_row = Tuple(new_values, schema)
            table_heap.update_tuple(old_row.rid, new_row)

        return len(matched_rows)

    def delete(self, table_name: str, where=None) -> int:
        """Xóa các record thỏa WHERE và trả về số record đã xóa.

        ``where=None`` có nghĩa là xóa toàn bộ record trong table, tương tự
        ``DELETE FROM table`` không có mệnh đề WHERE.
        """
        table_heap = self.catalog.get_table_heap(table_name)
        matched_rows = self.select(table_name, where)

        for row in matched_rows:
            table_heap.delete_tuple(row.rid)

        return len(matched_rows)

    @staticmethod
    def _matches_where(row: Tuple, where) -> bool:
        if where is None:
            return True

        if isinstance(where, dict):
            return all(
                row.get_value(column_name) == expected_value
                for column_name, expected_value in where.items()
            )

        if callable(where):
            return bool(where(row))

        raise TypeError(
            "where phải là None, dict equality hoặc callable nhận một Tuple."
        )

    # ------------------------------------------------------------------
    # Index metadata API hiện có
    # ------------------------------------------------------------------

    def create_index(self, index_name, table_name, key_column_names, root_page_id):
        return self.catalog.create_index(
            index_name,
            table_name,
            key_column_names,
            root_page_id,
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def shutdown(self):
        """Flush toàn bộ page dirty và đóng file database."""
        self.buffer_pool_manager.shutdown()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.shutdown()

from storage.disk.disk_manager import DiskManager
from storage.buffer.buffer_pool_manager import BufferPoolManager
from storage.catalog.catalog import Catalog
from storage.catalog.table_metadata import TableMetadata
from storage.catalog.index_metadata import IndexMetadata
from storage.constants import BUFFER_POOL_SIZE
from storage.record.tuple import Tuple
from storage.record.rid import RID
from storage.record.schema import Schema
from storage.table.table_iterator import TableIterator
from storage.index.index_manager import IndexManager
from storage.index.bplus_tree.index_iterator import IndexIterator


class StorageEngine:
    """
    Attributes:
        disk_manager (DiskManager): I/O thô trên file .db.
        buffer_pool_manager (BufferPoolManager): cache page trong RAM.
        catalog (Catalog): metadata table/index, chịu trách nhiệm persist.
        index_manager (IndexManager): điều phối B+Tree index cho từng table.
    """

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def __init__(self, db_file_path: str, buffer_pool_size: int = BUFFER_POOL_SIZE):
        self.disk_manager = DiskManager(db_file_path)
        self.buffer_pool_manager = BufferPoolManager(
            self.disk_manager,
            buffer_pool_size,
        )
        self.catalog = Catalog(self.buffer_pool_manager)
        self.index_manager = IndexManager(
            self.buffer_pool_manager,
            self.catalog,
        )

    def flush(self) -> None:
        """Ghi toàn bộ page dirty đang cache trong buffer pool xuống disk.

        Khác với shutdown(), flush() không đóng file db - dùng khi cần
        checkpoint giữa chừng (ví dụ sau mỗi transaction) mà vẫn tiếp tục
        dùng engine sau đó.
        """
        self.buffer_pool_manager.flush_all_pages()

    def shutdown(self) -> None:
        """Flush toàn bộ page dirty và đóng file database."""
        self.buffer_pool_manager.shutdown()

    def __enter__(self) -> "StorageEngine":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.shutdown()

    # ------------------------------------------------------------------
    # Table metadata
    # ------------------------------------------------------------------

    def create_table(self, table_name: str, schema: Schema) -> TableMetadata:
        """Tạo table mới, cấp phát heap page đầu tiên, trả về TableMetadata."""
        return self.catalog.create_table(table_name, schema)

    def drop_table(self, table_name: str) -> None:
        """Xóa table khỏi catalog và giải phóng toàn bộ HeapPage vật lý của nó."""
        self.catalog.drop_table(table_name)

    def list_tables(self) -> list:
        """Trả về danh sách tên table hiện có."""
        return self.catalog.list_tables()

    def get_table_metadata(self, table_name: str) -> TableMetadata:
        return self.catalog.get_table_metadata(table_name)

    def get_schema(self, table_name: str) -> Schema:
        return self.catalog.get_table_metadata(table_name).schema

    # ------------------------------------------------------------------
    # Record access
    # ------------------------------------------------------------------

    def insert_tuple(self, table_name: str, values) -> RID:
        """
        Chèn 1 record mới vào table và vào tất cả index của table đó.

        `values` có thể là list giá trị thô (theo đúng thứ tự cột của
        schema) hoặc một Tuple có sẵn. Trả về RID của record vừa insert.
        """
        table_heap = self.catalog.get_table_heap(table_name)
        row = self._as_tuple(values, table_heap.schema)

        # Kiểm tra unique index trước khi ghi vào TableHeap, tránh trường
        # hợp TableHeap đã có row nhưng B+Tree từ chối vì trùng key.
        self.index_manager.validate_insert(table_name, row)

        rid = table_heap.insert_tuple(row)

        self.index_manager.insert_entry(table_name, row, rid)

        return rid

    def get_tuple(self, table_name: str, rid: RID) -> Tuple:
        """Đọc trực tiếp một record theo RID."""
        return self.catalog.get_table_heap(table_name).get_tuple(rid)

    def update_tuple(self, table_name: str, rid: RID, new_values) -> RID:
        """
        Ghi đè toàn bộ giá trị của record tại `rid` bằng `new_values`, đồng
        bộ lại mọi index của table.

        LƯU Ý: nếu record mới không còn vừa trong page cũ, TableHeap sẽ dời
        nó sang page khác -> RID có thể thay đổi. Hàm này luôn trả về RID
        mới nhất, caller phải dùng giá trị trả về thay cho `rid` cũ.
        """
        table_heap = self.catalog.get_table_heap(table_name)
        schema = table_heap.schema

        old_row = table_heap.get_tuple(rid)
        new_row = self._as_tuple(new_values, schema)

        # Kiểm tra unique key trước khi sửa dữ liệu thật.
        self.index_manager.validate_update(table_name, old_row, new_row)

        new_rid = table_heap.update_tuple(rid, new_row)

        # Cập nhật key/RID trong tất cả B+Tree.
        self.index_manager.update_entry(table_name, old_row, new_row, new_rid)

        return new_rid

    def delete_tuple(self, table_name: str, rid: RID) -> None:
        """Xóa record tại `rid` khỏi mọi index rồi khỏi TableHeap."""
        table_heap = self.catalog.get_table_heap(table_name)
        row = table_heap.get_tuple(rid)

        # Phải xóa khỏi index trước, vì việc lấy key cần đọc dữ liệu thật.
        self.index_manager.delete_entry(table_name, row)

        table_heap.delete_tuple(rid)

    # ------------------------------------------------------------------
    # Streaming scan
    # ------------------------------------------------------------------

    def scan_table(self, table_name: str) -> TableIterator:
        """
        Trả về iterator duyệt tuần tự toàn bộ record còn sống trong table,
        theo thứ tự page/slot vật lý (không đảm bảo thứ tự logic nào khác).
        """
        table_heap = self.catalog.get_table_heap(table_name)
        return TableIterator(table_heap)

    # ------------------------------------------------------------------
    # Index management
    # ------------------------------------------------------------------

    def create_index(
        self,
        index_name: str,
        table_name: str,
        key_column_names: list,
    ) -> IndexMetadata:
        """
        Tạo index mới cho table: tạo B+Tree, đưa toàn bộ dữ liệu đang có
        trong table vào cây, rồi lưu metadata vào Catalog.
        """
        return self.index_manager.create_index(
            index_name,
            table_name,
            key_column_names,
        )

    def drop_index(self, index_name: str) -> None:
        """
        Xóa metadata của index khỏi Catalog và bỏ B+Tree tương ứng khỏi
        cache của IndexManager.

        Cũng như drop_table(), thao tác này hiện chưa giải phóng lại các
        page vật lý mà B+Tree đã chiếm dụng.
        """
        self.catalog.drop_index(index_name)
        self.index_manager._index_trees.pop(index_name, None)

    def list_indexes(self, table_name: str = None) -> list:
        """
        Trả về danh sách IndexMetadata. Nếu `table_name` được truyền vào,
        chỉ trả về các index thuộc table đó; nếu không, trả về toàn bộ.
        """
        if table_name is not None:
            return self.catalog.get_indexes_for_table(table_name)
        return list(self.catalog.indexes.values())

    def get_index_metadata(self, index_name: str) -> IndexMetadata:
        return self.catalog.get_index_metadata(index_name)

    # ------------------------------------------------------------------
    # Index access
    # ------------------------------------------------------------------

    def lookup_index(self, index_name: str, key_values: list):
        """
        Tra cứu chính xác 1 key trong index, trả về RID nếu tồn tại,
        None nếu không tìm thấy.
        """
        metadata = self.catalog.get_index_metadata(index_name)
        tree = self.index_manager.get_index_tree(metadata)
        return tree.search(key_values)

    def scan_index(
        self,
        index_name: str,
        start_key_values: list = None,
        end_key_values: list = None,
    ) -> IndexIterator:
        """
        Trả về iterator duyệt các entry (key_values, rid) theo thứ tự key
        tăng dần.

        - Không truyền start/end: duyệt toàn bộ cây.
        - Chỉ truyền start_key_values: duyệt từ key >= start tới hết cây.
        - Truyền cả start_key_values và end_key_values: range scan trong
          khoảng [start, end] (2 đầu đều đóng).
        """
        metadata = self.catalog.get_index_metadata(index_name)
        tree = self.index_manager.get_index_tree(metadata)
        return IndexIterator(tree, start_key_values, end_key_values)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _as_tuple(values, schema: Schema) -> Tuple:
        """Chuẩn hóa `values` (list thô hoặc Tuple có sẵn) thành 1 Tuple mới
        gắn với `schema`, chưa có RID hợp lệ."""
        raw_values = values.values if isinstance(values, Tuple) else list(values)
        return Tuple(raw_values, schema)

    def __repr__(self) -> str:
        return (
            f"StorageEngine(tables={self.catalog.list_tables()}, "
            f"indexes={list(self.catalog.indexes.keys())})"
        )
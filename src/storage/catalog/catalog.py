import json

from storage.catalog.catalog_page import CatalogPage
from storage.catalog.table_metadata import TableMetadata
from storage.catalog.index_metadata import IndexMetadata
from storage.buffer.buffer_pool_manager import BufferPoolManager
from storage.table.table_heap import TableHeap
from storage.record.schema import Schema
from storage.constants import INVALID_PAGE_ID

# entry_type: byte đầu tiên của mỗi record trong CatalogPage
_ENTRY_COUNTER = 0   # bộ đếm _next_table_id / _next_index_id
_ENTRY_TABLE = 1     # 1 TableMetadata
_ENTRY_INDEX = 2     # 1 IndexMetadata


class Catalog:
    """
    Attributes:
        buffer_pool_manager (BufferPoolManager): dùng để tạo/mở TableHeap, BPlusTree,
                                                   và đọc/ghi CatalogPage.
        tables (dict[str, TableMetadata]): tên table -> metadata.
        indexes (dict[str, IndexMetadata]): tên index -> metadata.
        _table_heaps (dict[str, TableHeap]): cache TableHeap đã mở, tránh tạo lại.
        _next_table_id / _next_index_id (int): bộ đếm cấp id tự tăng.
        _catalog_page_id (int): page_id của CatalogPage đầu tiên trong chuỗi.
    """

    def __init__(self, buffer_pool_manager: BufferPoolManager):
        self.buffer_pool_manager = buffer_pool_manager

        self.tables: dict[str, TableMetadata] = {}
        self.indexes: dict[str, IndexMetadata] = {}
        self._table_heaps: dict[str, TableHeap] = {}

        self._next_table_id = 0
        self._next_index_id = 0

        disk_manager = buffer_pool_manager.disk_manager
        self._catalog_page_id = disk_manager.get_catalog_page_id()

        if self._catalog_page_id != INVALID_PAGE_ID:
            self._load()
        # nếu chưa có catalog page nào (database mới tinh) -> để trống,
        # page đầu tiên sẽ được cấp phát ở lần _persist() đầu tiên.

    # ---------------------------------------------------------------------
    # Table
    # ---------------------------------------------------------------------

    def create_table(self, table_name: str, schema: Schema) -> TableMetadata:
        """Tạo 1 table mới, cấp phát heap page đầu tiên, lưu metadata và persist."""
        if table_name in self.tables:
            raise ValueError(f"Table '{table_name}' đã tồn tại.")

        table_heap = TableHeap(self.buffer_pool_manager, schema)

        table_id = self._next_table_id
        self._next_table_id += 1

        metadata = TableMetadata(
            table_id=table_id,
            table_name=table_name,
            schema=schema,
            first_page_id=table_heap.get_first_page_id(),
        )
        self.tables[table_name] = metadata
        self._table_heaps[table_name] = table_heap

        self._persist()
        return metadata

    def get_table_metadata(self, table_name: str) -> TableMetadata:
        if table_name not in self.tables:
            raise ValueError(f"Table '{table_name}' không tồn tại.")
        return self.tables[table_name]

    def get_table_heap(self, table_name: str) -> TableHeap:
        """Trả về TableHeap đã sẵn sàng để insert/scan, mở lazy nếu chưa có trong cache."""
        if table_name not in self.tables:
            raise ValueError(f"Table '{table_name}' không tồn tại.")

        if table_name not in self._table_heaps:
            metadata = self.tables[table_name]
            self._table_heaps[table_name] = TableHeap(
                self.buffer_pool_manager,
                metadata.schema,
                first_page_id=metadata.first_page_id,
            )
        return self._table_heaps[table_name]

    def list_tables(self) -> list:
        return list(self.tables.keys())

    def drop_table(self, table_name: str) -> None:
        """
        Xóa table khỏi catalog và giải phóng toàn bộ HeapPage vật lý.

        Thứ tự thực hiện:
            1. Giữ lại TableHeap để biết chuỗi page cần xóa.
            2. Xóa metadata khỏi bộ nhớ.
            3. Persist catalog trước.
            4. Giải phóng các HeapPage sau.

        Persist catalog trước giúp tránh trường hợp catalog còn trỏ tới
        những page đã được đưa vào free-list.
        """
        if table_name not in self.tables:
            raise ValueError(f"Table '{table_name}' không tồn tại.")

        # Phải lấy TableHeap trước khi xóa metadata/cache.
        table_heap = self.get_table_heap(table_name)

        # Xóa metadata table trong RAM.
        del self.tables[table_name]
        self._table_heaps.pop(table_name, None)

        # Xóa metadata các index thuộc table.
        # Hiện mới xóa metadata index, chưa giải phóng B+Tree page.
        indexes_to_drop = [
            index_name
            for index_name, metadata in self.indexes.items()
            if metadata.table_name == table_name
        ]

        for index_name in indexes_to_drop:
            del self.indexes[index_name]

        # Ghi catalog mới xuống file trước.
        self._persist()

        # Sau khi catalog không còn trỏ tới table, giải phóng page vật lý.
        table_heap.delete_all_pages()

    # ---------------------------------------------------------------------
    # Index
    # ---------------------------------------------------------------------

    def create_index(
        self, index_name: str, table_name: str, key_column_names: list, root_page_id: int
    ) -> IndexMetadata:
        """
        Đăng ký metadata cho 1 index mới.
        LƯU Ý: root_page_id phải được cấp phát TRƯỚC bởi caller (thường là
        execution engine, gọi BPlusTree.create() rồi lấy root_page_id ra),
        vì Catalog không import trực tiếp BPlusTree để tránh phụ thuộc vòng
        giữa catalog <-> index.
        """
        if index_name in self.indexes:
            raise ValueError(f"Index '{index_name}' đã tồn tại.")
        if table_name not in self.tables:
            raise ValueError(f"Table '{table_name}' không tồn tại để tạo index.")

        index_id = self._next_index_id
        self._next_index_id += 1

        metadata = IndexMetadata(
            index_id=index_id,
            index_name=index_name,
            table_name=table_name,
            key_column_names=key_column_names,
            root_page_id=root_page_id,
        )
        self.indexes[index_name] = metadata
        self._persist()
        return metadata

    def get_index_metadata(self, index_name: str) -> IndexMetadata:
        if index_name not in self.indexes:
            raise ValueError(f"Index '{index_name}' không tồn tại.")
        return self.indexes[index_name]

    def get_indexes_for_table(self, table_name: str) -> list:
        return [meta for meta in self.indexes.values() if meta.table_name == table_name]

    def update_index_root_page_id(self, index_name: str, new_root_page_id: int) -> None:
        """Gọi mỗi khi BPlusTree tự thay đổi root (ví dụ sau khi root split)."""
        metadata = self.get_index_metadata(index_name)
        metadata.root_page_id = new_root_page_id
        self._persist()

    def drop_index(self, index_name: str) -> None:
        if index_name not in self.indexes:
            raise ValueError(f"Index '{index_name}' không tồn tại.")
        del self.indexes[index_name]
        self._persist()

    # ---------------------------------------------------------------------
    # Persistence (CatalogPage - lưu trong chính file .db, không dùng JSON rời)
    # ---------------------------------------------------------------------

    def _persist(self) -> None:
        """
        Ghi lại TOÀN BỘ state hiện tại (counter + tables + indexes) xuống chuỗi
        CatalogPage, tái sử dụng lại các page cũ trong chuỗi (reset nội dung,
        giữ nguyên page_id) thay vì cấp phát page mới mỗi lần gọi.
        """
        entries = self._build_entries()

        old_page_ids = self._walk_catalog_chain()
        used_page_ids = []

        entry_index = 0
        prev_page_id = None

        while entry_index < len(entries):
            if used_page_ids:
                # đã có ít nhất 1 page được dùng ở vòng trước -> cần page mới/tái sử dụng
                page_id = self._reuse_or_allocate_page(old_page_ids, len(used_page_ids))
            else:
                # page đầu tiên: tái sử dụng page cũ đầu chuỗi nếu có, không thì cấp phát mới
                page_id = self._reuse_or_allocate_page(old_page_ids, 0)

            page = self.buffer_pool_manager.fetch_page(page_id) if page_id in old_page_ids \
                else self.buffer_pool_manager.fetch_page(page_id)
            catalog_page = CatalogPage.init_new_page(page)

            while entry_index < len(entries):
                try:
                    catalog_page.insert_record(entries[entry_index])
                    entry_index += 1
                except Exception:
                    # page đầy (PageFullError) -> dừng vòng trong, sang page kế tiếp
                    break

            used_page_ids.append(page_id)

            if prev_page_id is not None:
                prev_page = self.buffer_pool_manager.fetch_page(prev_page_id)
                prev_catalog_page = CatalogPage(prev_page)
                prev_catalog_page.set_next_page_id(page_id)
                self.buffer_pool_manager.unpin_page(prev_page_id, is_dirty=True)

            prev_page_id = page_id
            self.buffer_pool_manager.unpin_page(page_id, is_dirty=True)

        # nếu catalog rỗng hoàn toàn (không có entry nào, kể cả counter - không xảy ra
        # trong thực tế vì counter luôn được ghi, nhưng phòng thủ) -> vẫn phải có tối
        # thiểu 1 page rỗng để catalog_page_id hợp lệ
        if not used_page_ids:
            page_id = self._reuse_or_allocate_page(old_page_ids, 0)
            page = self.buffer_pool_manager.fetch_page(page_id)
            CatalogPage.init_new_page(page)
            used_page_ids.append(page_id)
            self.buffer_pool_manager.unpin_page(page_id, is_dirty=True)

        # free các page cũ còn dư ra (không còn dùng tới sau khi ghi lại)
        leftover_page_ids = [pid for pid in old_page_ids if pid not in used_page_ids]
        for pid in leftover_page_ids:
            self.buffer_pool_manager.delete_page(pid)

        self._catalog_page_id = used_page_ids[0]
        self.buffer_pool_manager.disk_manager.set_catalog_page_id(self._catalog_page_id)

    def _build_entries(self) -> list:
        """Serialize toàn bộ counter + tables + indexes thành list các record bytes."""
        entries = []

        counter_payload = json.dumps({
            "next_table_id": self._next_table_id,
            "next_index_id": self._next_index_id,
        }).encode("utf-8")
        entries.append(bytes([_ENTRY_COUNTER]) + counter_payload)

        for meta in self.tables.values():
            payload = json.dumps(meta.to_dict()).encode("utf-8")
            entries.append(bytes([_ENTRY_TABLE]) + payload)

        for meta in self.indexes.values():
            payload = json.dumps(meta.to_dict()).encode("utf-8")
            entries.append(bytes([_ENTRY_INDEX]) + payload)

        return entries

    def _reuse_or_allocate_page(self, old_page_ids: list, position: int) -> int:
        """Lấy page_id để dùng ở vị trí `position` trong chuỗi mới.

        Ưu tiên tái sử dụng page cũ. Nếu phải tạo page mới thì giải phóng
        lần pin do new_page() tạo ra, vì _persist() sẽ fetch lại page này.
        """
        if position < len(old_page_ids):
            return old_page_ids[position]

        new_page = self.buffer_pool_manager.new_page()
        new_page_id = new_page.page_id

        self.buffer_pool_manager.unpin_page(
            new_page_id,
            is_dirty=True,
        )

        return new_page_id

    def _walk_catalog_chain(self) -> list:
        """Duyệt toàn bộ page_id hiện có trong chuỗi CatalogPage cũ, theo thứ tự."""
        if self._catalog_page_id == INVALID_PAGE_ID:
            return []

        page_ids = []
        current_id = self._catalog_page_id
        while current_id != INVALID_PAGE_ID:
            page = self.buffer_pool_manager.fetch_page(current_id)
            catalog_page = CatalogPage(page)
            page_ids.append(current_id)
            next_id = catalog_page.get_next_page_id()
            self.buffer_pool_manager.unpin_page(current_id, is_dirty=False)
            current_id = next_id
        return page_ids

    def _load(self) -> None:
        """Đọc lại toàn bộ counter + tables + indexes từ chuỗi CatalogPage."""
        current_id = self._catalog_page_id
        while current_id != INVALID_PAGE_ID:
            page = self.buffer_pool_manager.fetch_page(current_id)
            catalog_page = CatalogPage(page)

            for slot_id in catalog_page.get_all_live_slot_ids():
                raw = catalog_page.get_record(slot_id)
                self._decode_entry(raw)

            next_id = catalog_page.get_next_page_id()
            self.buffer_pool_manager.unpin_page(current_id, is_dirty=False)
            current_id = next_id

    def _decode_entry(self, raw: bytes) -> None:
        entry_type = raw[0]
        payload = json.loads(raw[1:].decode("utf-8"))

        if entry_type == _ENTRY_COUNTER:
            self._next_table_id = payload["next_table_id"]
            self._next_index_id = payload["next_index_id"]
        elif entry_type == _ENTRY_TABLE:
            metadata = TableMetadata.from_dict(payload)
            self.tables[metadata.table_name] = metadata
        elif entry_type == _ENTRY_INDEX:
            metadata = IndexMetadata.from_dict(payload)
            self.indexes[metadata.index_name] = metadata

    def __repr__(self) -> str:
        return f"Catalog(tables={list(self.tables.keys())}, indexes={list(self.indexes.keys())})"
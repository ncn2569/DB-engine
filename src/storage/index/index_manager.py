"""
Điều phối giữa:

    Catalog <-> TableHeap <-> BPlusTree

IndexManager chịu trách nhiệm:
    - Tạo index mới.
    - Mở lại B+Tree từ metadata.
    - Cache các B+Tree đang sử dụng.
    - Lấy key từ Tuple.
    - Đồng bộ root_page_id khi root thay đổi.
"""

from storage.buffer.buffer_pool_manager import BufferPoolManager
from storage.catalog.catalog import Catalog
from storage.catalog.index_metadata import IndexMetadata
from storage.record.tuple import Tuple
from storage.table.table_iterator import TableIterator
from storage.index.bplus_tree.bplus_tree import (
    BPlusTree,
    DuplicateKeyError,
)
from storage.record.rid import RID
from storage.errors import StorageError
class IndexManager:

    def __init__(
        self,
        buffer_pool_manager: BufferPoolManager,
        catalog: Catalog,
    ):
        self.buffer_pool_manager = buffer_pool_manager
        self.catalog = catalog

        # index_name -> BPlusTree
        self._index_trees: dict[str, BPlusTree] = {}

    # ------------------------------------------------------------------
    # Create index
    # ------------------------------------------------------------------

    def create_index(
        self,
        index_name: str,
        table_name: str,
        key_column_names: list,
    ) -> IndexMetadata:
        """
        Tạo B+Tree mới và đưa những record đang có trong table vào index.
        """
        if not isinstance(key_column_names, list) or not key_column_names:
            raise ValueError(
                "key_column_names phải là list có ít nhất một cột."
            )

        if len(key_column_names) != len(set(key_column_names)):
            raise ValueError(
                "Danh sách cột của index không được chứa tên trùng nhau."
            )

        # Kiểm tra index_name trước khi cấp phát B+Tree page.
        if index_name in self.catalog.indexes:
            raise ValueError(
                f"Index '{index_name}' đã tồn tại."
            )

        table_heap = self.catalog.get_table_heap(table_name)
        schema = table_heap.schema

        # Lấy kiểu dữ liệu của các cột index.
        # get_column_index() sẽ báo lỗi nếu cột không tồn tại.
        column_types = [
            schema.get_column(
                schema.get_column_index(column_name)
            ).column_type
            for column_name in key_column_names
        ]

        # Tạo cây mới với một leaf page rỗng làm root.
        tree = BPlusTree.create(
            buffer_pool_manager=self.buffer_pool_manager,
            num_key_columns=len(key_column_names),
            column_types=column_types,
        )

        # Đưa dữ liệu đang có trong TableHeap vào B+Tree.
        for row in TableIterator(table_heap):
            key_values = self.extract_key(
                row,
                key_column_names,
            )

            tree.insert(key_values, row.rid)

        # Lưu metadata với root cuối cùng.
        # Root có thể đã thay đổi trong quá trình insert dữ liệu cũ.
        metadata = self.catalog.create_index(
            index_name=index_name,
            table_name=table_name,
            key_column_names=key_column_names,
            root_page_id=tree.get_root_page_id(),
        )

        self._index_trees[index_name] = tree

        return metadata

    # ------------------------------------------------------------------
    # Open index
    # ------------------------------------------------------------------

    def get_index_tree(
        self,
        index_metadata: IndexMetadata,
    ) -> BPlusTree:
        """
        Lấy B+Tree từ cache.

        Nếu cây chưa được cache, mở lại cây dựa vào metadata
        đã được đọc từ Catalog.
        """
        index_name = index_metadata.index_name

        if index_name in self._index_trees:
            return self._index_trees[index_name]

        table_metadata = self.catalog.get_table_metadata(
            index_metadata.table_name
        )
        schema = table_metadata.schema

        column_types = [
            schema.get_column(
                schema.get_column_index(column_name)
            ).column_type
            for column_name in index_metadata.key_column_names
        ]

        tree = BPlusTree(
            buffer_pool_manager=self.buffer_pool_manager,
            root_page_id=index_metadata.root_page_id,
            num_key_columns=len(index_metadata.key_column_names),
            column_types=column_types,
        )

        self._index_trees[index_name] = tree

        return tree

    def get_indexes_for_table(self, table_name: str) -> list:
        """
        Trả về danh sách:

            [(IndexMetadata, BPlusTree), ...]
        """
        metadata_list = self.catalog.get_indexes_for_table(table_name)

        return [
            (metadata, self.get_index_tree(metadata))
            for metadata in metadata_list
        ]

    # ------------------------------------------------------------------
    # Key helpers
    # ------------------------------------------------------------------

    @staticmethod
    def extract_key(
        row: Tuple,
        key_column_names: list,
    ) -> list:
        """
        Lấy key từ Tuple theo đúng thứ tự cột của index.
        """
        return [
            row.get_value(column_name)
            for column_name in key_column_names
        ]

    # ------------------------------------------------------------------
    # Root synchronization
    # ------------------------------------------------------------------

    def sync_root(
        self,
        index_metadata: IndexMetadata,
        tree: BPlusTree,
    ) -> None:
        """
        Cập nhật Catalog nếu B+Tree vừa thay đổi root do split hoặc shrink.
        """
        new_root_page_id = tree.get_root_page_id()

        if new_root_page_id == index_metadata.root_page_id:
            return

        self.catalog.update_index_root_page_id(
            index_metadata.index_name,
            new_root_page_id,
        )
    # ------------------------------------------------------------------
    # Insert index entry
    # ------------------------------------------------------------------

    def validate_insert(
        self,
        table_name: str,
        row: Tuple,
    ) -> None:
        """
        Kiểm tra key của row có bị trùng trong index hay không.

        Phải gọi trước khi insert row vào TableHeap để tránh trường hợp
        TableHeap đã có row nhưng B+Tree từ chối vì trùng key.
        """
        indexes = self.get_indexes_for_table(table_name)

        for metadata, tree in indexes:
            key_values = self.extract_key(
                row,
                metadata.key_column_names,
            )

            existing_rid = tree.search(key_values)

            if existing_rid is not None:
                raise DuplicateKeyError(
                    f"Key {key_values} đã tồn tại trong "
                    f"index '{metadata.index_name}'."
                )
    # ------------------------------------------------------------------
    # Update index entry
    # ------------------------------------------------------------------

    def validate_update(
        self,
        table_name: str,
        old_row: Tuple,
        new_row: Tuple,
    ) -> None:
        """
        Kiểm tra key mới có đụng unique index hay không.
        """
        indexes = self.get_indexes_for_table(table_name)

        for metadata, tree in indexes:
            old_key = self.extract_key(
                old_row,
                metadata.key_column_names,
            )

            new_key = self.extract_key(
                new_row,
                metadata.key_column_names,
            )

            # Key không đổi thì chắc chắn không trùng với row khác
            # do index hiện tại là unique index.
            if old_key == new_key:
                continue

            existing_rid = tree.search(new_key)

            if (
                existing_rid is not None
                and existing_rid != old_row.rid
            ):
                raise DuplicateKeyError(
                    f"Key mới {new_key} đã tồn tại trong "
                    f"index '{metadata.index_name}'."
                )
    def insert_entry(
        self,
        table_name: str,
        row: Tuple,
        rid: RID,
    ) -> None:
        """
        Thêm key -> RID vào tất cả index của table.
        """
        indexes = self.get_indexes_for_table(table_name)

        for metadata, tree in indexes:
            key_values = self.extract_key(
                row,
                metadata.key_column_names,
            )

            tree.insert(key_values, rid)

            # Insert có thể làm root split.
            self.sync_root(metadata, tree)

    # ------------------------------------------------------------------
    # Delete index entry
    # ------------------------------------------------------------------

    def delete_entry(
        self,
        table_name: str,
        row: Tuple,
    ) -> None:
        """
        Xóa key của row khỏi tất cả index thuộc table.
        """
        indexes = self.get_indexes_for_table(table_name)

        for metadata, tree in indexes:
            key_values = self.extract_key(
                row,
                metadata.key_column_names,
            )

            deleted = tree.delete(key_values)

            if not deleted:
                raise StorageError(
                    f"Không tìm thấy key {key_values} trong "
                    f"index '{metadata.index_name}'."
                )

            # Delete có thể làm root bị shrink.
            self.sync_root(metadata, tree)
    def update_entry(
        self,
        table_name: str,
        old_row: Tuple,
        new_row: Tuple,
        new_rid: RID,
    ) -> None:
        """
        Cập nhật tất cả index sau khi TableHeap update record.

        Phải cập nhật index nếu:
            - Key thay đổi.
            - RID thay đổi.
        """
        indexes = self.get_indexes_for_table(table_name)

        for metadata, tree in indexes:
            old_key = self.extract_key(
                old_row,
                metadata.key_column_names,
            )

            new_key = self.extract_key(
                new_row,
                metadata.key_column_names,
            )

            key_changed = old_key != new_key
            rid_changed = old_row.rid != new_rid

            if not key_changed and not rid_changed:
                continue

            deleted = tree.delete(old_key)

            if not deleted:
                raise StorageError(
                    f"Không tìm thấy key cũ {old_key} trong "
                    f"index '{metadata.index_name}'."
                )

            tree.insert(new_key, new_rid)

            # Delete hoặc insert đều có thể làm root thay đổi.
            self.sync_root(metadata, tree)

    def search_by_where(
            self,
            table_name: str,
            where,
        ):
            """
            Tìm RID bằng index nếu điều kiện WHERE phù hợp.

            Trả về:
                (False, None): không có index phù hợp.
                (True, None): có index nhưng không tìm thấy key.
                (True, RID): có index và tìm thấy record.
            """
            if not isinstance(where, dict):
                return False, None

            indexes = self.get_indexes_for_table(table_name)

            for metadata, tree in indexes:
                # Composite index chỉ dùng được khi WHERE có đủ tất cả
                # cột key của index.
                can_use_index = all(
                    column_name in where
                    for column_name in metadata.key_column_names
                )

                if not can_use_index:
                    continue

                key_values = [
                    where[column_name]
                    for column_name in metadata.key_column_names
                ]

                rid = tree.search(key_values)

                return True, rid

            return False, None
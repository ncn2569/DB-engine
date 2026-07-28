"""
bplus_tree.py
Điều phối toàn bộ logic của B+Tree: search, insert, delete với đầy đủ
split (khi node đầy), merge/borrow (khi node underflow sau delete), và
tự động thăng/hạ root khi cây tăng/giảm độ sâu.

Đây là file phức tạp nhất trong storage engine - nên viết test kỹ với
random insert/delete + verify bằng index_iterator (duyệt toàn bộ key
phải luôn ra thứ tự tăng dần) trước khi tin tưởng đưa vào dùng thật.

Quy ước "path" xuyên suốt file này: path = danh sách page_id từ ROOT
tới LEAF (bao gồm cả 2 đầu), lấy được từ _find_leaf_path(key).
"""

from storage.buffer.buffer_pool_manager import BufferPoolManager
from storage.index.bplus_tree.bplus_tree_page import BPlusTreePage
from storage.index.bplus_tree.leaf_page import LeafPage
from storage.index.bplus_tree.internal_page import InternalPage
from storage.index.bplus_tree.key_codec import KeyCodec
from storage.record.rid import RID
from storage.constants import INVALID_PAGE_ID, PageType
from storage.errors import StorageError


class DuplicateKeyError(StorageError):
    """Insert với key đã tồn tại sẵn trong index (index hiện tại là UNIQUE index)."""
    pass


class BPlusTree:
    """
    Attributes:
        buffer_pool_manager (BufferPoolManager)
        root_page_id (int): thay đổi theo thời gian khi root split/shrink -
                             caller (catalog) PHẢI gọi get_root_page_id() sau
                             insert/delete và persist lại nếu giá trị đổi.
        num_key_columns (int)
        column_types (list[ColumnType]): kiểu dữ liệu từng cột trong composite key,
                                          dùng để encode/decode qua KeyCodec.
    """

    def __init__(
        self,
        buffer_pool_manager: BufferPoolManager,
        root_page_id: int,
        num_key_columns: int,
        column_types: list,
    ):
        self.buffer_pool_manager = buffer_pool_manager
        self.root_page_id = root_page_id
        self.num_key_columns = num_key_columns
        self.column_types = column_types

    @classmethod
    def create(cls, buffer_pool_manager: BufferPoolManager, num_key_columns: int, column_types: list) -> "BPlusTree":
        """Tạo 1 B+Tree hoàn toàn mới: cấp phát 1 leaf page rỗng làm root."""
        page = buffer_pool_manager.new_page()
        root_leaf = LeafPage.init_new_page(page, num_key_columns)
        buffer_pool_manager.unpin_page(root_leaf.page_id, is_dirty=True)
        return cls(buffer_pool_manager, root_leaf.page_id, num_key_columns, column_types)

    def get_root_page_id(self) -> int:
        return self.root_page_id

    # ---------------------------------------------------------------------
    # Search
    # ---------------------------------------------------------------------

    def search(self, key_values: list):
        """Tìm RID ứng với key_values. Trả về None nếu không tồn tại."""
        key = KeyCodec.encode_composite(key_values, self.column_types)
        path = self._find_leaf_path(key)
        leaf_id = path[-1]
        leaf = self._fetch_leaf(leaf_id)
        value = leaf.find_value(key)
        self._unpin(leaf_id, False)
        return value

    # ---------------------------------------------------------------------
    # Insert
    # ---------------------------------------------------------------------

    def insert(self, key_values: list, rid: RID) -> None:
        """
        Chèn (key_values, rid) vào cây. Raise DuplicateKeyError nếu key đã tồn tại.
        Có thể làm root_page_id thay đổi (nếu root split lần đầu) - kiểm tra
        get_root_page_id() sau khi gọi hàm này nếu cần persist lại catalog.
        """
        key = KeyCodec.encode_composite(key_values, self.column_types)
        path = self._find_leaf_path(key)
        leaf_id = path[-1]
        leaf = self._fetch_leaf(leaf_id)

        if leaf.find_value(key) is not None:
            self._unpin(leaf_id, False)
            raise DuplicateKeyError(f"Key {key_values} đã tồn tại trong index.")

        if not leaf.is_full(leaf.max_keys):
            leaf.insert_entry(key, rid)
            self._unpin(leaf_id, True)
            return

        # Leaf đầy -> split trước, sau đó chèn vào nửa phù hợp.
        # (an toàn vì sau split mỗi nửa có ~max_keys/2 entry, luôn còn ít nhất 1 chỗ trống,
        #  trừ trường hợp max_keys == 1, xem note ở cuối file)
        new_page = self.buffer_pool_manager.new_page()
        new_leaf = LeafPage.init_new_page(new_page, self.num_key_columns)
        split_key = leaf.split(new_leaf)

        if key < split_key:
            leaf.insert_entry(key, rid)
        else:
            new_leaf.insert_entry(key, rid)

        self._unpin(new_leaf.page_id, True)

        ancestors = path[:-1]  # tất cả internal node phía trên leaf (có thể rỗng nếu leaf là root)
        self._insert_into_parent(ancestors, leaf, new_leaf.page_id, split_key)
        self._unpin(leaf_id, True)

    def _insert_into_parent(self, ancestors: list, left_node, right_child_id: int, key: bytes) -> None:
        """
        Gắn (key, right_child_id) vào parent của left_node. left_node đã được
        caller pin sẵn - hàm này KHÔNG unpin left_node (trách nhiệm của caller).

        ancestors: path từ root tới (không bao gồm) left_node. Nếu rỗng,
        left_node chính là root hiện tại -> cần tạo root mới.
        """
        if not ancestors:
            new_root_page = self.buffer_pool_manager.new_page()
            new_root = InternalPage.init_new_page(new_root_page, self.num_key_columns)
            new_root.set_initial_entries(left_node.page_id, key, right_child_id)

            left_node.parent_page_id = new_root.page_id
            left_node._flush_header()
            self._set_parent_pointer(right_child_id, new_root.page_id)

            self.root_page_id = new_root.page_id
            self._unpin(new_root.page_id, True)
            return

        parent_page_id = ancestors[-1]
        parent = self._fetch_internal(parent_page_id)
        after_index = parent.find_child_position(left_node.page_id)

        if parent.num_keys < parent.max_keys:
            parent.insert_entry(key, right_child_id, after_index)
            self._set_parent_pointer(right_child_id, parent_page_id)
            self._unpin(parent_page_id, True)
            return

        # Parent đầy -> gom toàn bộ key/children hiện tại + entry mới vào list
        # tạm trong bộ nhớ, tính mid, ghi lại 2 nửa. Cách này tránh phải tính
        # toán offset phức tạp khi "chèn rồi mới tách" trên page cố định kích thước.
        old_keys = parent.get_all_keys()
        old_children = parent.get_all_children()

        merged_keys = old_keys[:after_index] + [key] + old_keys[after_index:]
        merged_children = (
            old_children[:after_index + 1] + [right_child_id] + old_children[after_index + 1:]
        )

        mid = len(merged_keys) // 2
        promoted_key = merged_keys[mid]

        left_keys, left_children = merged_keys[:mid], merged_children[:mid + 1]
        right_keys, right_children = merged_keys[mid + 1:], merged_children[mid + 1:]

        new_internal_page = self.buffer_pool_manager.new_page()
        new_internal = InternalPage.init_new_page(new_internal_page, self.num_key_columns)

        for i, k in enumerate(left_keys):
            parent._write_key(i, k)
        for i, c in enumerate(left_children):
            parent._write_child(i, c)
        parent.num_keys = len(left_keys)
        parent._flush_header()

        for i, k in enumerate(right_keys):
            new_internal._write_key(i, k)
        for i, c in enumerate(right_children):
            new_internal._write_child(i, c)
        new_internal.num_keys = len(right_keys)
        new_internal.parent_page_id = parent.parent_page_id
        new_internal._flush_header()

        for c in right_children:
            self._set_parent_pointer(c, new_internal.page_id)

        self._unpin(new_internal.page_id, True)
        self._insert_into_parent(ancestors[:-1], parent, new_internal.page_id, promoted_key)
        self._unpin(parent_page_id, True)

    # ---------------------------------------------------------------------
    # Delete
    # ---------------------------------------------------------------------

    def delete(self, key_values: list) -> bool:
        """
        Xoá entry ứng với key_values. Trả về True nếu xoá thành công,
        False nếu key không tồn tại. Có thể làm root_page_id thay đổi
        (nếu root shrink) - kiểm tra get_root_page_id() sau khi gọi.
        """
        key = KeyCodec.encode_composite(key_values, self.column_types)
        path = self._find_leaf_path(key)
        leaf_id = path[-1]
        leaf = self._fetch_leaf(leaf_id)

        deleted = leaf.delete_entry(key)
        if not deleted:
            self._unpin(leaf_id, False)
            return False

        if leaf.page_id == self.root_page_id:
            # root là leaf duy nhất trong cây -> không cần rebalance dù có ít key
            self._unpin(leaf_id, True)
            return True

        min_keys = max(1, leaf.max_keys // 2)
        if leaf.num_keys >= min_keys:
            self._unpin(leaf_id, True)
            return True

        self._handle_leaf_underflow(path, leaf)
        return True

    def _handle_leaf_underflow(self, path: list, leaf: LeafPage) -> None:
        """path = [..., parent_id, leaf_id]. leaf đã được caller pin sẵn."""
        parent_page_id = path[-2]
        parent = self._fetch_internal(parent_page_id)
        child_index = parent.find_child_position(leaf.page_id)

        # 1) thử mượn từ sibling phải
        if child_index < parent.num_keys:
            right_id = parent.get_child(child_index + 1)
            right_sibling = self._fetch_leaf(right_id)
            sibling_min = max(1, right_sibling.max_keys // 2)
            if right_sibling.num_keys > sibling_min:
                new_sep = leaf.borrow_from_right(right_sibling)
                parent._write_key(child_index, new_sep)
                parent._flush_header()
                self._unpin(right_id, True)
                self._unpin(leaf.page_id, True)
                self._unpin(parent_page_id, True)
                return
            self._unpin(right_id, False)

        # 2) thử mượn từ sibling trái
        if child_index > 0:
            left_id = parent.get_child(child_index - 1)
            left_sibling = self._fetch_leaf(left_id)
            sibling_min = max(1, left_sibling.max_keys // 2)
            if left_sibling.num_keys > sibling_min:
                new_sep = leaf.borrow_from_left(left_sibling)
                parent._write_key(child_index - 1, new_sep)
                parent._flush_header()
                self._unpin(left_id, True)
                self._unpin(leaf.page_id, True)
                self._unpin(parent_page_id, True)
                return
            self._unpin(left_id, False)

        # 3) không mượn được -> merge (ưu tiên merge với sibling phải nếu có)
        if child_index < parent.num_keys:
            right_id = parent.get_child(child_index + 1)
            right_sibling = self._fetch_leaf(right_id)
            leaf.merge_from(right_sibling)
            parent.delete_entry_at(child_index)
            self._unpin(right_id, False)
            self.buffer_pool_manager.delete_page(right_id)
            self._unpin(leaf.page_id, True)
        else:
            left_id = parent.get_child(child_index - 1)
            left_sibling = self._fetch_leaf(left_id)
            left_sibling.merge_from(leaf)
            parent.delete_entry_at(child_index - 1)
            self._unpin(leaf.page_id, False)
            self.buffer_pool_manager.delete_page(leaf.page_id)
            self._unpin(left_id, True)

        self._handle_internal_underflow(path[:-2], parent)

    def _handle_internal_underflow(self, ancestors: list, node: InternalPage) -> None:
        """
        ancestors = path từ root tới (không bao gồm) node. node đã được
        caller pin sẵn (qua _fetch_internal trong _handle_leaf_underflow
        hoặc trong lần đệ quy trước).
        """
        if not ancestors:
            # node là root hiện tại
            if node.num_keys == 0:
                # root rỗng, còn đúng 1 child -> hạ child đó thành root mới
                only_child_id = node.get_child(0)
                self._set_parent_pointer(only_child_id, INVALID_PAGE_ID)
                old_root_id = node.page_id
                self._unpin(old_root_id, False)
                self.buffer_pool_manager.delete_page(old_root_id)
                self.root_page_id = only_child_id
            else:
                self._unpin(node.page_id, True)
            return

        min_keys = max(1, node.max_keys // 2)
        if node.num_keys >= min_keys:
            self._unpin(node.page_id, True)
            return

        parent_page_id = ancestors[-1]
        parent = self._fetch_internal(parent_page_id)
        child_index = parent.find_child_position(node.page_id)

        # 1) mượn từ sibling phải
        if child_index < parent.num_keys:
            right_id = parent.get_child(child_index + 1)
            right_sibling = self._fetch_internal(right_id)
            sibling_min = max(1, right_sibling.max_keys // 2)
            if right_sibling.num_keys > sibling_min:
                separator = parent.get_key(child_index)
                new_sep = node.borrow_from_right(separator, right_sibling)
                parent._write_key(child_index, new_sep)
                parent._flush_header()
                self._set_parent_pointer(node.get_child(node.num_keys), node.page_id)
                self._unpin(right_id, True)
                self._unpin(node.page_id, True)
                self._unpin(parent_page_id, True)
                return
            self._unpin(right_id, False)

        # 2) mượn từ sibling trái
        if child_index > 0:
            left_id = parent.get_child(child_index - 1)
            left_sibling = self._fetch_internal(left_id)
            sibling_min = max(1, left_sibling.max_keys // 2)
            if left_sibling.num_keys > sibling_min:
                separator = parent.get_key(child_index - 1)
                new_sep = node.borrow_from_left(separator, left_sibling)
                parent._write_key(child_index - 1, new_sep)
                parent._flush_header()
                self._set_parent_pointer(node.get_child(0), node.page_id)
                self._unpin(left_id, True)
                self._unpin(node.page_id, True)
                self._unpin(parent_page_id, True)
                return
            self._unpin(left_id, False)

        # 3) merge
        if child_index < parent.num_keys:
            right_id = parent.get_child(child_index + 1)
            right_sibling = self._fetch_internal(right_id)
            separator = parent.get_key(child_index)
            moved_children = right_sibling.get_all_children()
            node.merge_from(separator, right_sibling)
            for c in moved_children:
                self._set_parent_pointer(c, node.page_id)
            parent.delete_entry_at(child_index)
            self._unpin(right_id, False)
            self.buffer_pool_manager.delete_page(right_id)
            self._unpin(node.page_id, True)
        else:
            left_id = parent.get_child(child_index - 1)
            left_sibling = self._fetch_internal(left_id)
            separator = parent.get_key(child_index - 1)
            moved_children = node.get_all_children()
            left_sibling.merge_from(separator, node)
            for c in moved_children:
                self._set_parent_pointer(c, left_sibling.page_id)
            parent.delete_entry_at(child_index - 1)
            self._unpin(node.page_id, False)
            self.buffer_pool_manager.delete_page(node.page_id)
            self._unpin(left_id, True)

        self._handle_internal_underflow(ancestors[:-1], parent)

    # ---------------------------------------------------------------------
    # Traversal helpers
    # ---------------------------------------------------------------------

    def _find_leaf_path(self, key: bytes) -> list:
        """Trả về danh sách page_id từ root tới leaf chứa (hoặc lẽ ra chứa) key."""
        path = []
        current_id = self.root_page_id
        while True:
            path.append(current_id)
            node = self._fetch_node(current_id)
            if node.page_type == PageType.BPLUS_TREE_LEAF_PAGE:
                self._unpin(current_id, False)
                return path
            child_index = node.find_child_index(key)
            child_id = node.get_child(child_index)
            self._unpin(current_id, False)
            current_id = child_id

    def _fetch_node(self, page_id: int):
        """Fetch và bọc page thành LeafPage hoặc InternalPage dựa vào page_type."""
        page = self.buffer_pool_manager.fetch_page(page_id)
        probe = BPlusTreePage(page)

        if probe.page_type == PageType.BPLUS_TREE_LEAF_PAGE:
            return LeafPage(page)

        if probe.page_type == PageType.BPLUS_TREE_INTERNAL_PAGE:
            return InternalPage(page)

        self._unpin(page_id, False)
        raise StorageError(
            f"Page {page_id} không phải B+Tree page: page_type={probe.page_type}"
        )

    def _fetch_leaf(self, page_id: int) -> LeafPage:
        page = self.buffer_pool_manager.fetch_page(page_id)
        return LeafPage(page)

    def _fetch_internal(self, page_id: int) -> InternalPage:
        page = self.buffer_pool_manager.fetch_page(page_id)
        return InternalPage(page)

    def _set_parent_pointer(self, child_page_id: int, new_parent_id: int) -> None:
        child = self._fetch_node(child_page_id)
        if child.parent_page_id != new_parent_id:
            child.parent_page_id = new_parent_id
            child._flush_header()
        self._unpin(child_page_id, True)

    def _unpin(self, page_id: int, is_dirty: bool) -> None:
        self.buffer_pool_manager.unpin_page(page_id, is_dirty)

    def __repr__(self) -> str:
        return f"BPlusTree(root_page_id={self.root_page_id}, num_key_columns={self.num_key_columns})"
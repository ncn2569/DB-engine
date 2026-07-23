"""
index_iterator.py
Duyệt tuần tự qua các entry (key, RID) của B+Tree theo thứ tự key tăng dần,
bằng cách đi theo linked-list các leaf page (next_leaf_page_id) - không cần
quay lại root, giúp range scan hiệu quả (đây là lý do B+Tree leaf luôn được
nối thành linked list, khác với B-Tree thuần).

Hỗ trợ 2 chế độ:
    - Duyệt toàn bộ cây: IndexIterator(tree)
    - Range scan: IndexIterator(tree, start_key_values=[...], end_key_values=[...])
      (end_key_values=None nghĩa là không giới hạn, duyệt tới hết cây)
"""

from storage.index.bplus_tree.bplus_tree import BPlusTree
from storage.index.bplus_tree.key_codec import KeyCodec
from storage.constants import INVALID_PAGE_ID, PageType


class IndexIterator:
    """
    Attributes:
        tree (BPlusTree)
        _current_leaf_id (int)
        _current_index (int): vị trí entry hiện tại trong leaf đang duyệt.
        _current_num_keys (int): num_keys của leaf hiện tại (cache để khỏi fetch lại).
        _end_key (bytes | None): nếu có, dừng khi gặp key > end_key.
        _finished (bool)
    """

    def __init__(self, tree: BPlusTree, start_key_values: list = None, end_key_values: list = None):
        self.tree = tree
        self.buffer_pool_manager = tree.buffer_pool_manager
        self._finished = False

        self._end_key = None
        if end_key_values is not None:
            self._end_key = KeyCodec.encode_composite(end_key_values, tree.column_types)

        if start_key_values is not None:
            start_key = KeyCodec.encode_composite(start_key_values, tree.column_types)
            path = tree._find_leaf_path(start_key)
            leaf_id = path[-1]
            leaf = tree._fetch_leaf(leaf_id)
            index = leaf.find_key_index(start_key)  # vị trí đầu tiên >= start_key
            num_keys = leaf.num_keys
            next_leaf_id = leaf.next_leaf_page_id
            self.buffer_pool_manager.unpin_page(leaf_id, False)

            self._current_leaf_id = leaf_id
            self._current_index = index
            self._current_num_keys = num_keys
            self._next_leaf_id_cache = next_leaf_id

            if index >= num_keys:
                self._advance_to_next_leaf()
        else:
            self._current_leaf_id = self._find_leftmost_leaf_id()
            self._current_index = 0
            leaf = tree._fetch_leaf(self._current_leaf_id)
            self._current_num_keys = leaf.num_keys
            self._next_leaf_id_cache = leaf.next_leaf_page_id
            self.buffer_pool_manager.unpin_page(self._current_leaf_id, False)

            if self._current_num_keys == 0:
                self._advance_to_next_leaf()

    def _find_leftmost_leaf_id(self) -> int:
        current_id = self.tree.root_page_id
        while True:
            node = self.tree._fetch_node(current_id)
            if node.page_type == PageType.BPLUS_TREE_LEAF_PAGE:
                self.buffer_pool_manager.unpin_page(current_id, False)
                return current_id
            child_id = node.get_child(0)
            self.buffer_pool_manager.unpin_page(current_id, False)
            current_id = child_id

    def _advance_to_next_leaf(self) -> None:
        """Chuyển sang leaf kế tiếp qua next_leaf_page_id. Set _finished=True nếu hết."""
        next_id = self._next_leaf_id_cache
        if next_id == INVALID_PAGE_ID:
            self._finished = True
            return

        leaf = self.tree._fetch_leaf(next_id)
        self._current_leaf_id = next_id
        self._current_index = 0
        self._current_num_keys = leaf.num_keys
        self._next_leaf_id_cache = leaf.next_leaf_page_id
        self.buffer_pool_manager.unpin_page(next_id, False)

        if self._current_num_keys == 0:
            self._advance_to_next_leaf()

    # ---------------------------------------------------------------------
    # Python iterator protocol
    # ---------------------------------------------------------------------

    def __iter__(self):
        return self

    def __next__(self):
        """Trả về tuple (key_values, rid). Raise StopIteration khi hết."""
        if self._finished:
            raise StopIteration

        leaf = self.tree._fetch_leaf(self._current_leaf_id)
        raw_key = leaf.get_key(self._current_index)

        if self._end_key is not None and raw_key > self._end_key:
            self.buffer_pool_manager.unpin_page(self._current_leaf_id, False)
            self._finished = True
            raise StopIteration

        rid = leaf.get_value(self._current_index)
        self.buffer_pool_manager.unpin_page(self._current_leaf_id, False)

        key_values = KeyCodec.decode_composite(raw_key, self.tree.column_types)

        self._current_index += 1
        if self._current_index >= self._current_num_keys:
            self._advance_to_next_leaf()

        return key_values, rid

    def __repr__(self) -> str:
        return (
            f"IndexIterator(current_leaf_id={self._current_leaf_id}, "
            f"current_index={self._current_index}, finished={self._finished})"
        )
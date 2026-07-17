"""
internal_page.py
Internal node của B+Tree: lưu num_keys key làm "separator" và num_keys + 1
con trỏ (page_id) tới các node con. Quy ước kinh điển của B+Tree:

    children[0] chứa mọi entry có key  <  keys[0]
    children[i] chứa mọi entry có key  >= keys[i-1]  và  < keys[i]   (0 < i < num_keys)
    children[num_keys] chứa mọi entry có key >= keys[num_keys-1]

Layout (sau BASE_HEADER 18 byte, xem bplus_tree_page.py):

| offset (từ đầu page) | field           | size                          |
|------------------------|-----------------|---------------------------------|
| BASE_HEADER_SIZE       | keys array      | max_keys * key_size             |
| + keys array           | children array  | (max_keys + 1) * CHILD_PTR_SIZE |

Internal node KHÔNG có header riêng ngoài base header (khác LeafPage có
thêm next_leaf_page_id) - vì internal node không cần liên kết ngang.
"""

import struct

from storage.page.page import Page
from storage.index.bplus_tree.bplus_tree_page import (
    BPlusTreePage,
    BASE_HEADER_SIZE,
    BASE_HEADER_FORMAT,
)
from storage.constants import PAGE_SIZE, INVALID_PAGE_ID, MAX_KEY_SIZE, PageType
from storage.errors import PageFullError

CHILD_PTR_FORMAT = "<i"
CHILD_PTR_SIZE = struct.calcsize(CHILD_PTR_FORMAT)  # = 4 bytes


class InternalPage(BPlusTreePage):
    """
    Attributes (ngoài các attribute kế thừa từ BPlusTreePage):
        max_keys (int): sức chứa tối đa (số key) của node này.
    """

    def __init__(self, page: Page):
        super().__init__(page)
        self._keys_start_offset = BASE_HEADER_SIZE
        self.max_keys = InternalPage.compute_max_keys(self.num_key_columns)
        self._children_start_offset = self._keys_start_offset + self.max_keys * self.key_size

    def _flush_header(self) -> None:
        """Internal page chỉ có base header, không có phần riêng."""
        self._flush_base_header()

    # ---------------------------------------------------------------------
    # Khởi tạo node mới
    # ---------------------------------------------------------------------

    @classmethod
    def init_new_page(cls, page: Page, num_key_columns: int) -> "InternalPage":
        base_header = struct.pack(
            BASE_HEADER_FORMAT,
            PageType.BPLUS_TREE_INTERNAL_PAGE,
            page.page_id,
            0,  # is_leaf = False
            INVALID_PAGE_ID,  # parent_page_id
            0,  # num_keys
            num_key_columns,
            0,  # lsn
        )
        page.write_bytes(0, base_header)
        return cls(page)

    @staticmethod
    def compute_max_keys(num_key_columns: int) -> int:
        """
        Tính sức chứa tối đa (số key) của 1 internal node.
        available = PAGE_SIZE - BASE_HEADER_SIZE phải chứa vừa:
            max_keys * key_size + (max_keys + 1) * CHILD_PTR_SIZE
        => max_keys = (available - CHILD_PTR_SIZE) // (key_size + CHILD_PTR_SIZE)
        """
        key_size = num_key_columns * MAX_KEY_SIZE
        available = PAGE_SIZE - BASE_HEADER_SIZE
        max_keys = (available - CHILD_PTR_SIZE) // (key_size + CHILD_PTR_SIZE)
        return max(1, max_keys)

    # ---------------------------------------------------------------------
    # Truy cập children array
    # ---------------------------------------------------------------------

    def _child_offset(self, index: int) -> int:
        return self._children_start_offset + index * CHILD_PTR_SIZE

    def get_child(self, index: int) -> int:
        """index chạy từ 0 tới num_keys (tổng num_keys + 1 children)."""
        if index < 0 or index > self.num_keys:
            raise IndexError(
                f"child index={index} ngoài phạm vi (num_keys={self.num_keys}) "
                f"trong internal page_id={self.page_id}."
            )
        raw = self.page.read_bytes(self._child_offset(index), CHILD_PTR_SIZE)
        (page_id,) = struct.unpack(CHILD_PTR_FORMAT, raw)
        return page_id

    def _write_child(self, index: int, page_id: int) -> None:
        packed = struct.pack(CHILD_PTR_FORMAT, page_id)
        self.page.write_bytes(self._child_offset(index), packed)

    def get_all_children(self) -> list:
        return [self.get_child(i) for i in range(self.num_keys + 1)]

    # ---------------------------------------------------------------------
    # Khởi tạo node với đúng 1 key + 2 children (dùng khi root split lần đầu)
    # ---------------------------------------------------------------------

    def set_initial_entries(self, left_child_id: int, key: bytes, right_child_id: int) -> None:
        """Dùng khi node này trở thành root mới sau lần split đầu tiên của cây."""
        self._write_child(0, left_child_id)
        self._write_key(0, key)
        self._write_child(1, right_child_id)
        self.num_keys = 1
        self._flush_header()

    # ---------------------------------------------------------------------
    # Tìm child để đi xuống khi traverse
    # ---------------------------------------------------------------------

    def find_child_index(self, search_key: bytes) -> int:
        """
        Trả về index của child cần đi xuống để tìm search_key, theo đúng
        quy ước: children[i] chứa key trong [keys[i-1], keys[i]).
        Đây là find_key_index (bisect_left) nhưng nếu key trùng khớp chính
        xác với keys[index], phải đi sang PHẢI (index + 1) vì quy ước
        "children[i] chứa key >= keys[i-1]".
        """
        keys = self.get_all_keys()
        index = 0
        while index < self.num_keys and search_key >= keys[index]:
            index += 1
        return index

    # ---------------------------------------------------------------------
    # Insert (chèn 1 separator key + con trỏ child mới, sau khi 1 child bị split)
    # ---------------------------------------------------------------------

    def insert_entry(self, key: bytes, new_child_id: int, after_child_index: int) -> None:
        """
        Chèn key mới vào vị trí `after_child_index` trong mảng key, và
        new_child_id vào vị trí `after_child_index + 1` trong mảng children
        (tức là child bên PHẢI của key vừa chèn).

        Gọi bởi BPlusTree ngay sau khi 1 child (leaf hoặc internal) bị split:
        after_child_index = vị trí của child cũ (bên trái) trong mảng children
        của node này.

        Raise PageFullError nếu node đã đạt max_keys.
        """
        if self.num_keys >= self.max_keys:
            raise PageFullError(
                f"Internal page_id={self.page_id} đã đầy (max_keys={self.max_keys})."
            )

        # dịch key từ vị trí after_child_index trở đi sang phải 1 vị trí
        for i in range(self.num_keys, after_child_index, -1):
            self._write_key(i, self.get_key(i - 1))

        self._write_key(after_child_index, key)

        # dịch children từ vị trí after_child_index + 1 trở đi sang phải 1 vị trí
        for i in range(self.num_keys + 1, after_child_index + 1, -1):
            self._write_child(i, self.get_child(i - 1))

        self._write_child(after_child_index + 1, new_child_id)

        self.num_keys += 1
        self._flush_header()

    # ---------------------------------------------------------------------
    # Delete (dùng khi rebalancing sau khi 1 child bị merge/xoá)
    # ---------------------------------------------------------------------

    def delete_entry_at(self, key_index: int) -> None:
        """
        Xoá key tại key_index VÀ child ngay bên phải của nó (key_index + 1).
        Dùng khi child bên phải đã bị merge vào child bên trái và không còn tồn tại.
        """
        for i in range(key_index, self.num_keys - 1):
            self._write_key(i, self.get_key(i + 1))

        for i in range(key_index + 1, self.num_keys):
            self._write_child(i, self.get_child(i + 1))

        self.num_keys -= 1
        self._flush_header()

    def find_child_position(self, child_page_id: int) -> int:
        """Tìm vị trí (index) của 1 child_page_id trong mảng children. Raise ValueError nếu không tìm thấy."""
        for i in range(self.num_keys + 1):
            if self.get_child(i) == child_page_id:
                return i
        raise ValueError(
            f"child_page_id={child_page_id} không tồn tại trong internal page_id={self.page_id}."
        )

    # ---------------------------------------------------------------------
    # Split (dùng khi insert làm node vượt quá max_keys)
    # ---------------------------------------------------------------------

    def split(self, new_internal: "InternalPage") -> bytes:
        """
        Tách node hiện tại làm 2. Khác với leaf split, key ở giữa (mid)
        được ĐẨY LÊN parent (không giữ lại ở cả 2 bên) - đây là điểm khác
        biệt kinh điển giữa leaf-split và internal-split trong B+Tree.

        Trả về "split key" (key được đẩy lên parent).
        """
        mid = self.num_keys // 2
        split_key = self.get_key(mid)

        # new_internal nhận các key SAU mid (không bao gồm mid), và children tương ứng
        for i in range(mid + 1, self.num_keys):
            new_internal._write_key(i - mid - 1, self.get_key(i))
        for i in range(mid + 1, self.num_keys + 1):
            new_internal._write_child(i - mid - 1, self.get_child(i))

        new_internal.num_keys = self.num_keys - mid - 1
        new_internal.parent_page_id = self.parent_page_id

        self.num_keys = mid

        new_internal._flush_header()
        self._flush_header()

        return split_key

    # ---------------------------------------------------------------------
    # Merge / Redistribute (dùng khi delete làm node underflow)
    # ---------------------------------------------------------------------

    def merge_from(self, separator_key: bytes, right_sibling: "InternalPage") -> None:
        """
        Gộp right_sibling vào cuối self. separator_key là key trong PARENT
        đang phân tách self và right_sibling - key này bị "kéo xuống" làm
        key nối giữa 2 phần (đặc trưng của internal-node merge, khác leaf merge).
        """
        self._write_key(self.num_keys, separator_key)

        for i in range(right_sibling.num_keys):
            self._write_key(self.num_keys + 1 + i, right_sibling.get_key(i))
        for i in range(right_sibling.num_keys + 1):
            self._write_child(self.num_keys + 1 + i, right_sibling.get_child(i))

        self.num_keys += right_sibling.num_keys + 1
        self._flush_header()

    def borrow_from_right(self, separator_key: bytes, right_sibling: "InternalPage") -> bytes:
        """
        Mượn child đầu tiên của right_sibling. separator_key (từ parent) được
        kéo xuống làm key cuối của self; key đầu tiên của right_sibling được
        đẩy lên làm separator mới cho parent.
        """
        self._write_key(self.num_keys, separator_key)
        self._write_child(self.num_keys + 1, right_sibling.get_child(0))
        self.num_keys += 1

        new_separator = right_sibling.get_key(0)

        for i in range(right_sibling.num_keys - 1):
            right_sibling._write_key(i, right_sibling.get_key(i + 1))
        for i in range(right_sibling.num_keys):
            right_sibling._write_child(i, right_sibling.get_child(i + 1))
        right_sibling.num_keys -= 1

        self._flush_header()
        right_sibling._flush_header()

        return new_separator

    def borrow_from_left(self, separator_key: bytes, left_sibling: "InternalPage") -> bytes:
        """Mượn child cuối cùng của left_sibling. Trả về separator key mới cho parent."""
        last_key_index = left_sibling.num_keys - 1
        last_child_index = left_sibling.num_keys

        borrowed_child = left_sibling.get_child(last_child_index)
        new_separator = left_sibling.get_key(last_key_index)

        for i in range(self.num_keys, 0, -1):
            self._write_key(i, self.get_key(i - 1))
        for i in range(self.num_keys + 1, 0, -1):
            self._write_child(i, self.get_child(i - 1))

        self._write_key(0, separator_key)
        self._write_child(0, borrowed_child)
        self.num_keys += 1

        left_sibling.num_keys -= 1

        self._flush_header()
        left_sibling._flush_header()

        return new_separator

    def __repr__(self) -> str:
        return (
            f"InternalPage(page_id={self.page_id}, num_keys={self.num_keys}/{self.max_keys}, "
            f"parent_page_id={self.parent_page_id})"
        )
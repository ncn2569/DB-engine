"""
leaf_page.py
Leaf node của B+Tree: lưu các cặp (key, RID) đã sắp xếp theo key, và
next_leaf_page_id để nối các leaf thành 1 linked list (phục vụ range scan
qua index_iterator.py mà không cần đi lại từ root).

Layout (sau BASE_HEADER 18 byte, xem bplus_tree_page.py):

| offset (từ đầu page)     | field              | size                  |
|---------------------------|--------------------|------------------------|
| BASE_HEADER_SIZE          | next_leaf_page_id  | 4                      |
| + 4                       | keys array         | max_keys * key_size    |
| + keys array              | values array (RID) | max_keys * RID_SIZE    |

max_keys được tính cố định dựa trên key_size (phụ thuộc num_key_columns)
sao cho vừa đúng PAGE_SIZE - đây là B+Tree dạng "array-based node" (khác
với slotted page): mọi entry cùng kích thước, không cần slot array.

Khi insert khiến node vượt quá max_keys, BPlusTree (ở tầng cao hơn) sẽ gọi
split() để tách node này làm 2.
"""

import struct

from storage.page.page import Page
from storage.index.bplus_tree.bplus_tree_page import (
    BPlusTreePage,
    BASE_HEADER_SIZE,
)
from storage.record.rid import RID
from storage.constants import PAGE_SIZE, INVALID_PAGE_ID, MAX_KEY_SIZE, PageType
from storage.errors import PageFullError

_LEAF_HEADER_FORMAT = "<i"  # next_leaf_page_id
_LEAF_HEADER_SIZE = struct.calcsize(_LEAF_HEADER_FORMAT)  # = 4 bytes

RID_SIZE = 8  # xem RID.to_bytes() / RID.from_bytes()


class LeafPage(BPlusTreePage):
    """
    Attributes (ngoài các attribute kế thừa từ BPlusTreePage):
        next_leaf_page_id (int): leaf kế tiếp theo thứ tự key tăng dần,
                                  INVALID_PAGE_ID nếu là leaf cuối cùng.
        max_keys (int): sức chứa tối đa của node này, tính từ key_size.
    """

    def __init__(self, page: Page):
        super().__init__(page)
        self._keys_start_offset = BASE_HEADER_SIZE + _LEAF_HEADER_SIZE
        self._load_leaf_header()
        self.max_keys = LeafPage.compute_max_keys(self.num_key_columns)
        self._values_start_offset = self._keys_start_offset + self.max_keys * self.key_size

    def _load_leaf_header(self) -> None:
        data = self.page.get_data()
        (next_leaf_page_id,) = struct.unpack(
            _LEAF_HEADER_FORMAT,
            data[BASE_HEADER_SIZE:BASE_HEADER_SIZE + _LEAF_HEADER_SIZE],
        )
        self.next_leaf_page_id = next_leaf_page_id

    def _flush_header(self) -> None:
        """Ghi lại cả base header lẫn leaf header."""
        self._flush_base_header()
        packed = struct.pack(_LEAF_HEADER_FORMAT, self.next_leaf_page_id)
        self.page.write_bytes(BASE_HEADER_SIZE, packed)

    # ---------------------------------------------------------------------
    # Khởi tạo node mới
    # ---------------------------------------------------------------------

    @classmethod
    def init_new_page(cls, page: Page, num_key_columns: int) -> "LeafPage":
        key_size = num_key_columns * MAX_KEY_SIZE
        # ghi tạm base header để __init__ đọc được num_key_columns đúng
        from storage.index.bplus_tree.bplus_tree_page import BASE_HEADER_FORMAT
        base_header = struct.pack(
            BASE_HEADER_FORMAT,
            PageType.BPLUS_TREE_LEAF_PAGE,
            page.page_id,
            1,  # is_leaf = True
            INVALID_PAGE_ID,  # parent_page_id
            0,  # num_keys
            num_key_columns,
            0,  # lsn
        )
        page.write_bytes(0, base_header)
        leaf_header = struct.pack(_LEAF_HEADER_FORMAT, INVALID_PAGE_ID)
        page.write_bytes(BASE_HEADER_SIZE, leaf_header)

        instance = cls(page)
        return instance

    @staticmethod
    def compute_max_keys(num_key_columns: int) -> int:
        """Tính sức chứa tối đa (số entry) của 1 leaf node dựa trên key_size."""
        key_size = num_key_columns * MAX_KEY_SIZE
        available = PAGE_SIZE - BASE_HEADER_SIZE - _LEAF_HEADER_SIZE
        entry_size = key_size + RID_SIZE
        return max(1, available // entry_size)

    # ---------------------------------------------------------------------
    # Truy cập values (RID) array
    # ---------------------------------------------------------------------

    def _value_offset(self, index: int) -> int:
        return self._values_start_offset + index * RID_SIZE

    def get_value(self, index: int) -> RID:
        if index < 0 or index >= self.num_keys:
            raise IndexError(
                f"index={index} ngoài phạm vi (num_keys={self.num_keys}) "
                f"trong leaf page_id={self.page_id}."
            )
        raw = self.page.read_bytes(self._value_offset(index), RID_SIZE)
        return RID.from_bytes(raw)

    def _write_value(self, index: int, rid: RID) -> None:
        self.page.write_bytes(self._value_offset(index), rid.to_bytes())

    # ---------------------------------------------------------------------
    # Search
    # ---------------------------------------------------------------------

    def find_value(self, search_key: bytes):
        """Tìm RID tương ứng với search_key. Trả về None nếu không tìm thấy."""
        index = self.find_key_index(search_key)
        if index < self.num_keys and self.get_key(index) == search_key:
            return self.get_value(index)
        return None

    # ---------------------------------------------------------------------
    # Insert
    # ---------------------------------------------------------------------

    def insert_entry(self, key: bytes, rid: RID) -> None:
        """
        Chèn 1 cặp (key, rid) vào đúng vị trí sắp xếp.
        Raise PageFullError nếu node đã đạt max_keys - caller (BPlusTree)
        phải gọi split() TRƯỚC khi node đầy, không nên để lỗi này xảy ra
        trong luồng bình thường.
        """
        if self.num_keys >= self.max_keys:
            raise PageFullError(
                f"Leaf page_id={self.page_id} đã đầy (max_keys={self.max_keys})."
            )

        index = self.find_key_index(key)

        # dịch toàn bộ entry từ index trở đi sang phải 1 vị trí
        for i in range(self.num_keys, index, -1):
            self._write_key(i, self.get_key(i - 1))
            self._write_value(i, self.get_value(i - 1))

        self._write_key(index, key)
        self._write_value(index, rid)
        self.num_keys += 1
        self._flush_header()

    # ---------------------------------------------------------------------
    # Delete
    # ---------------------------------------------------------------------

    def delete_entry(self, key: bytes) -> bool:
        """Xoá entry có key khớp chính xác. Trả về True nếu xoá thành công, False nếu không tìm thấy."""
        index = self.find_key_index(key)
        if index >= self.num_keys or self.get_key(index) != key:
            return False

        for i in range(index, self.num_keys - 1):
            self._write_key(i, self.get_key(i + 1))
            self._write_value(i, self.get_value(i + 1))

        self.num_keys -= 1
        self._flush_header()
        return True

    # ---------------------------------------------------------------------
    # Split (dùng khi insert làm node vượt quá max_keys)
    # ---------------------------------------------------------------------

    def split(self, new_leaf: "LeafPage") -> bytes:
        """
        Tách node hiện tại làm 2: nửa sau chuyển sang new_leaf (đã được
        khởi tạo rỗng từ trước bởi caller). Nối new_leaf vào linked list
        (self.next -> new_leaf, new_leaf.next -> next cũ của self).

        Trả về "split key" (key đầu tiên của new_leaf) - key này sẽ được
        đẩy lên (insert) vào parent internal node để phân biệt 2 nhánh con.
        """
        mid = self.num_keys // 2

        for i in range(mid, self.num_keys):
            new_leaf._write_key(i - mid, self.get_key(i))
            new_leaf._write_value(i - mid, self.get_value(i))

        new_leaf.num_keys = self.num_keys - mid
        new_leaf.parent_page_id = self.parent_page_id

        new_leaf.next_leaf_page_id = self.next_leaf_page_id
        self.next_leaf_page_id = new_leaf.page_id

        self.num_keys = mid

        split_key = new_leaf.get_key(0)

        self._flush_header()
        new_leaf._flush_header()

        return split_key

    # ---------------------------------------------------------------------
    # Merge / Redistribute (dùng khi delete làm node underflow)
    # ---------------------------------------------------------------------

    def merge_from(self, right_sibling: "LeafPage") -> None:
        """Gộp toàn bộ entry của right_sibling vào cuối self, cập nhật linked list."""
        for i in range(right_sibling.num_keys):
            self._write_key(self.num_keys + i, right_sibling.get_key(i))
            self._write_value(self.num_keys + i, right_sibling.get_value(i))

        self.num_keys += right_sibling.num_keys
        self.next_leaf_page_id = right_sibling.next_leaf_page_id

        self._flush_header()

    def borrow_from_right(self, right_sibling: "LeafPage") -> bytes:
        """
        Mượn 1 entry đầu tiên của right_sibling để tự cứu khỏi underflow.
        Trả về key mới cần cập nhật lên parent (separator key giữa self và right_sibling).
        """
        borrowed_key = right_sibling.get_key(0)
        borrowed_value = right_sibling.get_value(0)

        self._write_key(self.num_keys, borrowed_key)
        self._write_value(self.num_keys, borrowed_value)
        self.num_keys += 1

        for i in range(right_sibling.num_keys - 1):
            right_sibling._write_key(i, right_sibling.get_key(i + 1))
            right_sibling._write_value(i, right_sibling.get_value(i + 1))
        right_sibling.num_keys -= 1

        self._flush_header()
        right_sibling._flush_header()

        return right_sibling.get_key(0)  # separator mới = key đầu tiên còn lại bên phải

    def borrow_from_left(self, left_sibling: "LeafPage") -> bytes:
        """Mượn 1 entry cuối cùng của left_sibling. Trả về separator key mới."""
        last_index = left_sibling.num_keys - 1
        borrowed_key = left_sibling.get_key(last_index)
        borrowed_value = left_sibling.get_value(last_index)

        for i in range(self.num_keys, 0, -1):
            self._write_key(i, self.get_key(i - 1))
            self._write_value(i, self.get_value(i - 1))

        self._write_key(0, borrowed_key)
        self._write_value(0, borrowed_value)
        self.num_keys += 1

        left_sibling.num_keys -= 1

        self._flush_header()
        left_sibling._flush_header()

        return borrowed_key  # separator mới = key vừa mượn (giờ là key nhỏ nhất bên self)

    def __repr__(self) -> str:
        return (
            f"LeafPage(page_id={self.page_id}, num_keys={self.num_keys}/{self.max_keys}, "
            f"next_leaf_page_id={self.next_leaf_page_id}, parent_page_id={self.parent_page_id})"
        )
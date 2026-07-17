"""
bplus_tree_page.py
Base class chung cho InternalPage và LeafPage, chứa phần header dùng chung
và các thao tác cấp thấp: đọc/ghi mảng key (dạng bytes cố định, xem key_codec.py),
tìm kiếm nhị phân trên mảng key.

Layout header chung (little-endian, 18 byte), đặt ở đầu MỌI B+Tree page:

| offset | field            | size | ghi chú                                    |
|--------|------------------|------|------------------------------------------------|
| 0      | page_type        | 1    | PageType.BPLUS_TREE_INTERNAL_PAGE / LEAF_PAGE   |
| 1      | page_id          | 4    | tự mô tả (self-describing)                      |
| 5      | is_leaf          | 1    | 1 = leaf node, 0 = internal node                 |
| 6      | parent_page_id   | 4    | INVALID_PAGE_ID nếu là root                      |
| 10     | num_keys         | 2    | số key hiện có trong node                        |
| 12     | num_key_columns  | 2    | số cột tạo thành key (hỗ trợ composite key)       |
| 14     | lsn              | 4    | dùng cho WAL sau này   

Sau 17 byte này, InternalPage và LeafPage có phần header riêng (xem file
tương ứng) trước khi tới mảng key thật sự.

Key được lưu dạng bytes cố định (key_size = num_key_columns * MAX_KEY_SIZE),
order-preserving (xem key_codec.py) -> so sánh 2 key chỉ cần so sánh bytes
trực tiếp (bytes_a < bytes_b), không cần decode.
"""

import struct
import bisect

from storage.page.page import Page
from storage.constants import MAX_KEY_SIZE

BASE_HEADER_FORMAT = "<BiBiHHi"
BASE_HEADER_SIZE = struct.calcsize(BASE_HEADER_FORMAT)  # = 17 bytes


class BPlusTreePage:
    """
    Không dùng trực tiếp - InternalPage và LeafPage kế thừa class này.

    Attributes:
        page (Page): buffer thô chứa dữ liệu.
        page_id (int)
        is_leaf (bool)
        parent_page_id (int)
        num_keys (int)
        num_key_columns (int): số cột trong composite key.
        key_size (int): num_key_columns * MAX_KEY_SIZE, độ dài (byte) của 1 key.
        lsn (int)
    """

    def __init__(self, page: Page):
        self.page = page
        self._load_base_header()

    def _load_base_header(self) -> None:
        data = self.page.get_data()
        (
            page_type,
            page_id,
            is_leaf_raw,
            parent_page_id,
            num_keys,
            num_key_columns,
            lsn,
        ) = struct.unpack(BASE_HEADER_FORMAT, data[:BASE_HEADER_SIZE])

        self.page_type = page_type
        self.page_id = page_id
        self.is_leaf = bool(is_leaf_raw)
        self.parent_page_id = parent_page_id
        self.num_keys = num_keys
        self.num_key_columns = num_key_columns
        self.key_size = num_key_columns * MAX_KEY_SIZE
        self.lsn = lsn

    def _pack_base_header(self) -> bytes:
        return struct.pack(
            BASE_HEADER_FORMAT,
            self.page_type,
            self.page_id,
            1 if self.is_leaf else 0,
            self.parent_page_id,
            self.num_keys,
            self.num_key_columns,
            self.lsn,
        )

    def _flush_base_header(self) -> None:
        """Chỉ ghi lại 17 byte đầu. Subclass phải tự ghi thêm phần header riêng của nó."""
        self.page.write_bytes(0, self._pack_base_header())

    # ---------------------------------------------------------------------
    # Truy cập mảng key - offset bắt đầu do subclass cung cấp qua self._keys_start_offset
    # ---------------------------------------------------------------------

    def _key_offset(self, index: int) -> int:
        return self._keys_start_offset + index * self.key_size

    def get_key(self, index: int) -> bytes:
        """Đọc key tại vị trí index (0-based) trong mảng key."""
        if index < 0 or index >= self.num_keys:
            raise IndexError(
                f"index={index} ngoài phạm vi (num_keys={self.num_keys}) "
                f"trong page_id={self.page_id}."
            )
        return self.page.read_bytes(self._key_offset(index), self.key_size)

    def _write_key(self, index: int, key_bytes: bytes) -> None:
        if len(key_bytes) != self.key_size:
            raise ValueError(
                f"Độ dài key ({len(key_bytes)}) không khớp key_size ({self.key_size})."
            )
        self.page.write_bytes(self._key_offset(index), key_bytes)

    def get_all_keys(self) -> list:
        """Trả về danh sách toàn bộ key (bytes) hiện có trong node, theo thứ tự."""
        return [self.get_key(i) for i in range(self.num_keys)]

    # ---------------------------------------------------------------------
    # Tìm kiếm nhị phân
    # ---------------------------------------------------------------------

    def find_key_index(self, search_key: bytes) -> int:
        """
        Trả về vị trí (index) nhỏ nhất sao cho key tại đó >= search_key
        (giống bisect_left). Nếu search_key lớn hơn mọi key hiện có, trả về
        num_keys (vị trí "cuối mảng").
        Dùng chung cho cả insert (tìm vị trí chèn) lẫn search (kiểm tra
        key tại vị trí trả về có bằng search_key hay không).
        """
        keys = self.get_all_keys()
        return bisect.bisect_left(keys, search_key)

    def is_full(self, max_keys: int) -> bool:
        return self.num_keys >= max_keys

    def is_underflow(self, min_keys: int) -> bool:
        return self.num_keys < min_keys

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}(page_id={self.page_id}, "
            f"is_leaf={self.is_leaf}, num_keys={self.num_keys}, "
            f"parent_page_id={self.parent_page_id})"
        )
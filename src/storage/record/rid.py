"""
rid.py
RID (Record Identifier) - định danh duy nhất cho 1 record trong toàn bộ database,
gồm cặp (page_id, slot_id). Đây là "con trỏ" mà index (B+Tree) dùng để trỏ tới
vị trí thật sự của record trong table heap.

Thiết kế immutable (giống tuple trong Python) vì RID được dùng làm value
trong index, key trong dict, so sánh bằng nhau ở rất nhiều nơi - không nên
cho phép sửa đổi sau khi tạo.
"""

from storage.constants import INVALID_PAGE_ID, INVALID_SLOT_ID


class RID:
    """
    Attributes:
        page_id (int): id của page chứa record.
        slot_id (int): slot_id trong slotted page của page đó.
    """

    __slots__ = ("_page_id", "_slot_id")

    def __init__(self, page_id: int = INVALID_PAGE_ID, slot_id: int = INVALID_SLOT_ID):
        self._page_id = page_id
        self._slot_id = slot_id

    @property
    def page_id(self) -> int:
        return self._page_id

    @property
    def slot_id(self) -> int:
        return self._slot_id

    def is_valid(self) -> bool:
        return self._page_id != INVALID_PAGE_ID and self._slot_id != INVALID_SLOT_ID

    def to_bytes(self) -> bytes:
        """Đóng gói RID thành 8 byte (dùng khi lưu RID làm value trong B+Tree leaf)."""
        import struct
        return struct.pack("<ii", self._page_id, self._slot_id)

    @classmethod
    def from_bytes(cls, data: bytes) -> "RID":
        import struct
        page_id, slot_id = struct.unpack("<ii", data[:8])
        return cls(page_id, slot_id)

    def __eq__(self, other) -> bool:
        if not isinstance(other, RID):
            return NotImplemented
        return self._page_id == other._page_id and self._slot_id == other._slot_id

    def __hash__(self) -> int:
        return hash((self._page_id, self._slot_id))

    def __repr__(self) -> str:
        return f"RID(page_id={self._page_id}, slot_id={self._slot_id})"
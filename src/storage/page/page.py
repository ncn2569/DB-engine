"""
page.py
Đại diện cho 1 page ở dạng generic, thô (raw byte buffer) trong bộ nhớ.
Đây là "khung chứa" chung mà buffer_pool_manager sẽ nạp dữ liệu từ disk vào,
không biết gì về cấu trúc bên trong (slotted page, b+tree node...) - việc đó
do các class ở tầng cao hơn (SlottedPage, BPlusTreePage...) đảm nhiệm bằng cách
"bọc" (wrap) quanh buffer này.

Lưu ý: pin_count, is_dirty KHÔNG nằm ở đây - những thuộc tính đó thuộc về
BufferFrame (buffer/buffer_frame.py), vì Page chỉ là dữ liệu thô, còn
BufferFrame là metadata quản lý vòng đời của page trong buffer pool.
"""

from storage.constants import PAGE_SIZE, INVALID_PAGE_ID, PageType


class Page:
    """
    Buffer thô kích thước cố định PAGE_SIZE, gắn với 1 page_id.

    Attributes:
        page_id (int): id của page này (INVALID_PAGE_ID nếu chưa gán).
        data (bytearray): nội dung thô của page, luôn có độ dài PAGE_SIZE.
    """

    def __init__(self, page_id: int = INVALID_PAGE_ID):
        self.page_id = page_id
        self.data = bytearray(PAGE_SIZE)

    def get_data(self) -> bytes:
        """Trả về bản sao immutable (bytes) của toàn bộ nội dung page."""
        return bytes(self.data)

    def set_data(self, data: bytes) -> None:
        """
        Ghi đè toàn bộ nội dung page bằng data mới.
        Raise ValueError nếu độ dài không khớp PAGE_SIZE.
        """
        if len(data) != PAGE_SIZE:
            raise ValueError(
                f"Độ dài data ({len(data)}) không khớp PAGE_SIZE ({PAGE_SIZE})."
            )
        self.data[:] = data

    def read_bytes(self, offset: int, length: int) -> bytes:
        """Đọc `length` byte bắt đầu từ `offset` trong page."""
        if offset < 0 or offset + length > PAGE_SIZE:
            raise ValueError(
                f"Đọc ngoài phạm vi page: offset={offset}, length={length}, "
                f"PAGE_SIZE={PAGE_SIZE}."
            )
        return bytes(self.data[offset:offset + length])

    def write_bytes(self, offset: int, data: bytes) -> None:
        """Ghi `data` vào page bắt đầu từ `offset`."""
        if offset < 0 or offset + len(data) > PAGE_SIZE:
            raise ValueError(
                f"Ghi ngoài phạm vi page: offset={offset}, length={len(data)}, "
                f"PAGE_SIZE={PAGE_SIZE}."
            )
        self.data[offset:offset + len(data)] = data

    def reset(self, page_id: int = INVALID_PAGE_ID) -> None:
        """Reset page về trạng thái rỗng, gán page_id mới (dùng khi tái sử dụng frame)."""
        self.page_id = page_id
        self.data = bytearray(PAGE_SIZE)

    def __repr__(self) -> str:
        return f"Page(page_id={self.page_id}, size={len(self.data)})"
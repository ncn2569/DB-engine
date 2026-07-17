"""
buffer_frame.py
Đại diện cho 1 "khung chứa" (frame) trong buffer pool - nơi thực sự lưu trữ
1 đối tượng Page trong bộ nhớ, kèm theo metadata quản lý vòng đời của nó:
pin_count (đang được dùng bởi bao nhiêu nơi), is_dirty (đã bị sửa hay chưa).

Tách biệt với Page (page/page.py) vì Page chỉ là buffer dữ liệu thô,
còn BufferFrame là "vỏ bọc" quản lý cho buffer_pool_manager.
"""

from storage.page.page import Page
from storage.constants import INVALID_PAGE_ID


class BufferFrame:
    """
    Attributes:
        frame_id (int): vị trí (index) của frame này trong mảng frame của buffer pool.
        page (Page): đối tượng page hiện đang được frame này chứa.
        pin_count (int): số lượng "người dùng" đang giữ tham chiếu tới page này.
                          Page chỉ có thể bị evict khi pin_count == 0.
        is_dirty (bool): page đã bị chỉnh sửa kể từ lần đọc/flush gần nhất hay chưa.
                          Nếu True, phải ghi (flush) xuống disk trước khi evict.
    """

    def __init__(self, frame_id: int):
        self.frame_id = frame_id
        self.page: Page = Page(INVALID_PAGE_ID)
        self.pin_count: int = 0
        self.is_dirty: bool = False

    def reset(self, page_id: int = INVALID_PAGE_ID) -> None:
        """Reset frame về trạng thái rỗng để chuẩn bị nạp page mới vào."""
        self.page.reset(page_id)
        self.pin_count = 0
        self.is_dirty = False

    def pin(self) -> None:
        self.pin_count += 1

    def unpin(self) -> None:
        if self.pin_count > 0:
            self.pin_count -= 1

    def is_pinned(self) -> bool:
        return self.pin_count > 0

    def mark_dirty(self) -> None:
        self.is_dirty = True

    def __repr__(self) -> str:
        return (
            f"BufferFrame(frame_id={self.frame_id}, page_id={self.page.page_id}, "
            f"pin_count={self.pin_count}, is_dirty={self.is_dirty})"
        )
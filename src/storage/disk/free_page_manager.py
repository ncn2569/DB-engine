"""
free_page_manager.py
Quản lý danh sách các page đã bị xoá (deallocate) và có thể tái sử dụng,
tránh việc phải liên tục mở rộng file vật lý (allocate_new_page) khi có
page trống nằm sẵn ở giữa file.

Thiết kế: free-list dạng linked-list ngay trong nội dung page trống.
Mỗi page trống dùng 4 byte đầu tiên để lưu page_id của page trống kế tiếp
(INVALID_PAGE_ID nếu là cuối danh sách). free_page_list_head trong FileHeader
trỏ tới phần tử đầu tiên.

    [free_page_list_head] -> [page A: next=B] -> [page B: next=INVALID]
"""

import struct

from storage.constants import INVALID_PAGE_ID
from storage.disk.disk_manager import DiskManager

_NEXT_PAGE_FORMAT = "<i"  # 1 signed int 4 byte, dùng signed vì INVALID_PAGE_ID = -1
_NEXT_PAGE_FIELD_SIZE = struct.calcsize(_NEXT_PAGE_FORMAT)


class FreePageManager:
    """
    Cung cấp 2 thao tác chính:
        - allocate_page(): lấy 1 page_id để dùng (ưu tiên tái sử dụng free page)
        - free_page(page_id): trả 1 page_id về free-list để tái sử dụng sau này

    Attributes:
        disk_manager (DiskManager): dùng để đọc/ghi nội dung page và cập nhật header.
    """

    def __init__(self, disk_manager: DiskManager):
        self.disk_manager = disk_manager

    def allocate_page(self) -> int:
        """
        Trả về 1 page_id sẵn sàng để dùng.
        Ưu tiên lấy từ free-list (page đã từng bị free), nếu free-list rỗng
        thì mở rộng file vật lý để cấp phát page mới.
        """
        head = self.disk_manager.get_free_page_list_head()

        if head == INVALID_PAGE_ID:
            # free-list rỗng -> mở rộng file
            return self.disk_manager.allocate_new_page()

        # lấy page đầu free-list ra khỏi danh sách
        next_page_id = self._read_next_pointer(head)
        self.disk_manager.set_free_page_list_head(next_page_id)
        return head

    def free_page(self, page_id: int) -> None:
        """
        Đưa page_id vào đầu free-list để có thể tái sử dụng sau này.
        Không thực sự xoá nội dung file, chỉ đánh dấu page này đang free.

        Lưu ý: caller (table_heap, bplus_tree...) phải đảm bảo page_id này
        không còn được tham chiếu bởi bất kỳ cấu trúc dữ liệu nào trước khi free,
        và phải xin page này ra khỏi buffer pool (unpin, không dirty) trước khi gọi.
        """
        current_head = self.disk_manager.get_free_page_list_head()

        # ghi next-pointer trỏ tới head hiện tại vào đầu page_id vừa free
        self._write_next_pointer(page_id, current_head)

        # cập nhật head mới là page_id vừa free
        self.disk_manager.set_free_page_list_head(page_id)

    # ---------------------------------------------------------------------
    # Helpers: đọc/ghi next-pointer trong 4 byte đầu của 1 free page
    # ---------------------------------------------------------------------

    def _read_next_pointer(self, page_id: int) -> int:
        data = self.disk_manager.read_page(page_id)
        (next_page_id,) = struct.unpack(
            _NEXT_PAGE_FORMAT, data[:_NEXT_PAGE_FIELD_SIZE]
        )
        return next_page_id

    def _write_next_pointer(self, page_id: int, next_page_id: int) -> None:
        page_size = self.disk_manager.page_size
        packed = struct.pack(_NEXT_PAGE_FORMAT, next_page_id)
        # giữ nguyên phần còn lại của page (dù page đã free, phòng khi cần debug/inspect),
        # chỉ ghi đè 4 byte đầu tiên
        data = bytearray(page_size)
        data[:_NEXT_PAGE_FIELD_SIZE] = packed
        self.disk_manager.write_page(page_id, bytes(data))
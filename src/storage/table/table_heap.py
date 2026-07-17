"""
table_heap.py
Đại diện cho 1 table vật lý dưới dạng linked-list các HeapPage.
Cung cấp API insert/get/update/delete tuple, là nơi duy nhất mà tầng
execution engine (query executor) nên tương tác để đọc/ghi dữ liệu table.

Table heap chỉ biết first_page_id (điểm bắt đầu của chuỗi page) - việc này
nên được lưu trong catalog (table_metadata.py) để có thể mở lại table sau
khi restart database.
"""

from storage.buffer.buffer_pool_manager import BufferPoolManager
from storage.table.heap_page import HeapPage
from storage.record.tuple import Tuple
from storage.record.rid import RID
from storage.record.schema import Schema
from storage.record.serializer import Serializer
from storage.constants import INVALID_PAGE_ID, INVALID_PAGE_ID
from storage.errors import PageFullError, SlotNotFoundError


class TableHeap:
    """
    Attributes:
        buffer_pool_manager (BufferPoolManager): dùng để fetch/new/unpin page.
        schema (Schema): schema của table này, dùng để serialize/deserialize tuple.
        first_page_id (int): page_id của heap page đầu tiên trong chuỗi.
        _last_page_id (int): cache page_id của heap page cuối cùng, để insert
                              nhanh mà không cần duyệt lại từ đầu mỗi lần.
    """

    def __init__(
        self,
        buffer_pool_manager: BufferPoolManager,
        schema: Schema,
        first_page_id: int = None,
    ):
        self.buffer_pool_manager = buffer_pool_manager
        self.schema = schema

        if first_page_id is None:
            # Tạo table mới hoàn toàn -> cấp phát heap page đầu tiên
            new_page = HeapPage.init_new_page(self.buffer_pool_manager.new_page())
            self.first_page_id = new_page.page.page_id
            self._last_page_id = self.first_page_id
            self.buffer_pool_manager.unpin_page(self.first_page_id, is_dirty=True)
        else:
            # Mở lại table đã tồn tại -> duyệt tới cuối chuỗi để cache last_page_id
            self.first_page_id = first_page_id
            self._last_page_id = self._find_last_page_id(first_page_id)

    # ---------------------------------------------------------------------
    # Insert
    # ---------------------------------------------------------------------

    def insert_tuple(self, tup: Tuple) -> RID:
        """
        Serialize tuple theo schema và chèn vào heap page cuối cùng.
        Nếu page cuối đã đầy, tự động cấp phát page mới và nối vào chuỗi.
        Trả về RID của tuple vừa insert (đã được set vào tup.rid luôn).
        """
        data = Serializer.serialize(tup)

        current_page_id = self._last_page_id
        heap_page = self._fetch_heap_page(current_page_id)

        try:
            slot_id = heap_page.insert_record(data)
            self.buffer_pool_manager.unpin_page(current_page_id, is_dirty=True)
        except PageFullError:
            self.buffer_pool_manager.unpin_page(current_page_id, is_dirty=False)

            new_heap_page = HeapPage.init_new_page(self.buffer_pool_manager.new_page())
            new_page_id = new_heap_page.page.page_id

            # nối page cũ -> page mới
            old_heap_page = self._fetch_heap_page(current_page_id)
            old_heap_page.set_next_page_id(new_page_id)
            self.buffer_pool_manager.unpin_page(current_page_id, is_dirty=True)

            slot_id = new_heap_page.insert_record(data)
            self.buffer_pool_manager.unpin_page(new_page_id, is_dirty=True)

            self._last_page_id = new_page_id
            current_page_id = new_page_id

        rid = RID(current_page_id, slot_id)
        tup.set_rid(rid)
        return rid

    # ---------------------------------------------------------------------
    # Get
    # ---------------------------------------------------------------------

    def get_tuple(self, rid: RID) -> Tuple:
        """Đọc tuple tại RID cho trước. Raise SlotNotFoundError nếu record đã bị xoá."""
        heap_page = self._fetch_heap_page(rid.page_id)
        try:
            data = heap_page.get_record(rid.slot_id)
        finally:
            self.buffer_pool_manager.unpin_page(rid.page_id, is_dirty=False)

        tup = Serializer.deserialize(data, self.schema)
        tup.set_rid(rid)
        return tup

    # ---------------------------------------------------------------------
    # Update
    # ---------------------------------------------------------------------

    def update_tuple(self, rid: RID, new_tup: Tuple) -> RID:
        """
        Cập nhật tuple tại RID. Nếu record mới vẫn vừa trong page hiện tại
        (kể cả sau compact), RID được giữ nguyên.

        LƯU Ý QUAN TRỌNG: nếu record mới quá lớn, không vừa trong page hiện tại
        dù đã compact, table_heap sẽ xoá record cũ và insert như 1 tuple mới
        ở page khác -> RID SẼ THAY ĐỔI. Caller (executor) bắt buộc phải dùng
        RID trả về để cập nhật lại mọi index đang trỏ tới record này.
        """
        new_data = Serializer.serialize(new_tup)
        heap_page = self._fetch_heap_page(rid.page_id)

        try:
            heap_page.update_record(rid.slot_id, new_data)
            self.buffer_pool_manager.unpin_page(rid.page_id, is_dirty=True)
            new_tup.set_rid(rid)
            return rid
        except PageFullError:
            self.buffer_pool_manager.unpin_page(rid.page_id, is_dirty=False)
            self.delete_tuple(rid)
            return self.insert_tuple(new_tup)

    # ---------------------------------------------------------------------
    # Delete
    # ---------------------------------------------------------------------

    def delete_tuple(self, rid: RID) -> None:
        """Đánh dấu xoá tuple tại RID (tombstone, không thu hồi không gian ngay)."""
        heap_page = self._fetch_heap_page(rid.page_id)
        try:
            heap_page.delete_record(rid.slot_id)
        finally:
            self.buffer_pool_manager.unpin_page(rid.page_id, is_dirty=True)

    # ---------------------------------------------------------------------
    # Internal helpers
    # ---------------------------------------------------------------------

    def _fetch_heap_page(self, page_id: int) -> HeapPage:
        page = self.buffer_pool_manager.fetch_page(page_id)
        return HeapPage(page)


    def _find_last_page_id(self, first_page_id: int) -> int:
        current_id = first_page_id
        while True:
            heap_page = self._fetch_heap_page(current_id)
            next_id = heap_page.get_next_page_id()
            self.buffer_pool_manager.unpin_page(current_id, is_dirty=False)
            if next_id == INVALID_PAGE_ID:
                return current_id
            current_id = next_id
            
    def delete_all_pages(self) -> None:
        """
        Xóa toàn bộ HeapPage thuộc table và trả chúng về free-list.

        Phải đọc next_page_id trước khi xóa page hiện tại, vì sau khi
        delete_page() chạy thì nội dung page sẽ trở thành free-page metadata.
        """
        current_page_id = self.first_page_id

        while current_page_id != INVALID_PAGE_ID:
            # Fetch page hiện tại để đọc con trỏ sang page tiếp theo.
            heap_page = self._fetch_heap_page(current_page_id)
            next_page_id = heap_page.get_next_page_id()

            # delete_page() chỉ cho xóa page có pin_count == 0.
            self.buffer_pool_manager.unpin_page(
                current_page_id,
                is_dirty=False,
            )

            # Trả page vật lý về FreePageManager.
            self.buffer_pool_manager.delete_page(current_page_id)

            current_page_id = next_page_id

        # TableHeap này không còn page hợp lệ nữa.
        self.first_page_id = INVALID_PAGE_ID
        self._last_page_id = INVALID_PAGE_ID

    def get_first_page_id(self) -> int:
        return self.first_page_id

    def __repr__(self) -> str:
        return f"TableHeap(first_page_id={self.first_page_id}, last_page_id={self._last_page_id})"
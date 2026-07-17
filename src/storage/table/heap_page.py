"""
heap_page.py
Lớp mỏng bọc quanh SlottedPage, thêm các thao tác đặc thù cho heap page:
quản lý next_page_id (liên kết page trong table_heap) - phần logic slot/tuple
vẫn tái sử dụng hoàn toàn từ SlottedPage.
"""

from storage.page.slotted_page import SlottedPage
from storage.page.page import Page
from storage.constants import INVALID_PAGE_ID, PageType


class HeapPage(SlottedPage):
    """
    Kế thừa toàn bộ API của SlottedPage (insert_record, get_record, delete_record,
    update_record, compact...), chỉ bổ sung getter/setter cho next_page_id.
    """

    @classmethod
    def init_new_page(cls, page: Page) -> "HeapPage":
        slotted = SlottedPage.init_new_page(page, page_type=PageType.TABLE_HEAP_PAGE)
        heap_page = cls(page)
        heap_page.header = slotted.header
        return heap_page
    
    def get_next_page_id(self) -> int:
        return self.header.next_page_id

    def set_next_page_id(self, next_page_id: int) -> None:
        self.header.next_page_id = next_page_id
        self._flush_header()

    def has_next_page(self) -> bool:
        return self.header.next_page_id != INVALID_PAGE_ID

    def __repr__(self) -> str:
        return (
            f"HeapPage(page_id={self.page.page_id}, num_slots={self.header.num_slots}, "
            f"next_page_id={self.header.next_page_id}, free_space={self.get_free_space()})"
        )
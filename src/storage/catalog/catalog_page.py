"""
catalog_page.py
Page vật lý dùng để lưu metadata của Catalog (table metadata + index metadata)
NGAY TRONG file .db, thay vì file JSON riêng như trước.

Thiết kế: bọc quanh SlottedPage - y hệt cách HeapPage bọc quanh SlottedPage để
lưu tuple. Ở đây, mỗi "record" trong page là 1 entry catalog đã serialize
thành bytes (xem storage.catalog.catalog.py để biết cách encode/decode cụ thể -
CatalogPage không quan tâm nội dung bên trong record, chỉ lo việc insert/get/
delete/update theo slot_id, giống hệt HeapPage không biết gì về Tuple/Schema).

Khi 1 Catalog Page đầy (không đủ chỗ cho 1 record mới, kể cả sau compact),
Catalog (tầng trên) cấp phát thêm 1 CatalogPage mới và nối vào chuỗi qua
next_page_id - đúng cơ chế linked-list mà TableHeap đang dùng cho heap page.
"""

from storage.page.slotted_page import SlottedPage
from storage.page.page import Page
from storage.constants import INVALID_PAGE_ID, PageType


class CatalogPage(SlottedPage):
    """
    Kế thừa toàn bộ API của SlottedPage (insert_record, get_record, delete_record,
    update_record, compact, get_all_live_slot_ids...), chỉ bổ sung getter/setter
    cho next_page_id - giống hệt HeapPage.
    """

    @classmethod
    def init_new_page(cls, page: Page) -> "CatalogPage":
        slotted = SlottedPage.init_new_page(page, page_type=PageType.CATALOG_PAGE)
        catalog_page = cls(page)
        catalog_page.header = slotted.header
        return catalog_page

    def get_next_page_id(self) -> int:
        return self.header.next_page_id

    def set_next_page_id(self, next_page_id: int) -> None:
        self.header.next_page_id = next_page_id
        self._flush_header()

    def has_next_page(self) -> bool:
        return self.header.next_page_id != INVALID_PAGE_ID

    
    def __repr__(self) -> str:
        return (
            f"CatalogPage(page_id={self.page.page_id}, num_slots={self.header.num_slots}, "
            f"next_page_id={self.header.next_page_id}, free_space={self.get_free_space()})"
        )
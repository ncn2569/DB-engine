"""
table_iterator.py
Duyệt tuần tự qua toàn bộ tuple còn sống (chưa bị xoá) trong 1 TableHeap,
theo thứ tự: page đầu -> page cuối (theo next_page_id), trong mỗi page
duyệt slot_id từ nhỏ tới lớn.

Dùng theo kiểu Python iterator chuẩn:

    it = TableIterator(table_heap)
    for tup in it:
        ...
"""

from storage.table.table_heap import TableHeap
from storage.record.tuple import Tuple
from storage.record.rid import RID
from storage.constants import INVALID_PAGE_ID


class TableIterator:
    """
    Attributes:
        table_heap (TableHeap): table đang được duyệt.
        _current_page_id (int): page_id đang duyệt dở.
        _current_slot_ids (list[int]): danh sách slot_id còn sống của page hiện tại.
        _slot_cursor (int): vị trí hiện tại trong _current_slot_ids.
    """

    def __init__(self, table_heap: TableHeap):
        self.table_heap = table_heap
        self.buffer_pool_manager = table_heap.buffer_pool_manager

        self._current_page_id = table_heap.get_first_page_id()
        self._current_slot_ids: list[int] = []
        self._slot_cursor = 0
        self._load_slot_ids_for_current_page()

    def __iter__(self):
        return self

    def __next__(self) -> Tuple:
        while True:
            if self._slot_cursor < len(self._current_slot_ids):
                slot_id = self._current_slot_ids[self._slot_cursor]
                self._slot_cursor += 1

                rid = RID(self._current_page_id, slot_id)
                return self.table_heap.get_tuple(rid)

            # hết slot ở page hiện tại -> sang page kế tiếp
            next_page_id = self._advance_to_next_page()
            if next_page_id == INVALID_PAGE_ID:
                raise StopIteration

    def _load_slot_ids_for_current_page(self) -> None:
        heap_page = self.table_heap._fetch_heap_page(self._current_page_id)
        self._current_slot_ids = heap_page.get_all_live_slot_ids()
        self._slot_cursor = 0
        self.buffer_pool_manager.unpin_page(self._current_page_id, is_dirty=False)

    def _advance_to_next_page(self) -> int:
        heap_page = self.table_heap._fetch_heap_page(self._current_page_id)
        next_page_id = heap_page.get_next_page_id()
        self.buffer_pool_manager.unpin_page(self._current_page_id, is_dirty=False)

        if next_page_id == INVALID_PAGE_ID:
            return INVALID_PAGE_ID

        self._current_page_id = next_page_id
        self._load_slot_ids_for_current_page()
        return next_page_id

    def __repr__(self) -> str:
        return f"TableIterator(current_page_id={self._current_page_id})"
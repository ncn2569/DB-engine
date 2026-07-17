from storage.constants import BUFFER_POOL_SIZE
from storage.disk.disk_manager import DiskManager
from storage.disk.free_page_manager import FreePageManager
from storage.buffer.buffer_frame import BufferFrame
from storage.buffer.clock_replacer import ClockReplacer
from storage.page.page import Page
from storage.errors import BufferPoolFullError, PageNotFoundError


class BufferPoolManager:
    """
    Attributes:
        disk_manager (DiskManager): tầng I/O vật lý bên dưới.
        free_page_manager (FreePageManager): quản lý free-list các page đã xoá.
        pool_size (int): số lượng frame tối đa trong buffer pool.
        frames (list[BufferFrame]): mảng cố định các frame.
        page_table (dict): map page_id -> frame_id, để tra cứu nhanh page nào
                            đang ở frame nào.
        free_frame_list (list[int]): danh    frame_id còn trống, chưa dùng lần nào
                                      hoặc vừa được giải phóng.
        replacer (LRUReplacer): chính sách chọn nạn nhân để evict khi pool đầy.
    """

    def __init__(self, disk_manager: DiskManager, pool_size: int = BUFFER_POOL_SIZE,replacer = None):
        self.disk_manager = disk_manager
        self.free_page_manager = FreePageManager(disk_manager)
        self.pool_size = pool_size

        self.frames = [BufferFrame(frame_id=i) for i in range(pool_size)]
        self.page_table: dict[int, int] = {}
        self.free_frame_list: list[int] = list(range(pool_size))
        self.replacer = (
            replacer
            if replacer is not None
            else ClockReplacer(pool_size)
        )

    # ---------------------------------------------------------------------
    # Fetch / Unpin
    # ---------------------------------------------------------------------

    def fetch_page(self, page_id: int) -> Page:
            """
            Lấy page_id vào buffer pool (pin lại), trả về Page thô.
            Caller tự quyết định bọc Page bằng HeapPage, InternalPage, LeafPage...
            tuỳ ngữ cảnh sử dụng.
            """
            if page_id in self.page_table:
                frame_id = self.page_table[page_id]
                frame = self.frames[frame_id]
                frame.pin()
                self.replacer.record_access(frame_id)
                self.replacer.pin(frame_id)
                return frame.page

            frame_id = self._get_free_frame_or_evict()
            frame = self.frames[frame_id]

            raw_data = self.disk_manager.read_page(page_id)
            frame.reset(page_id)
            frame.page.set_data(raw_data)
            frame.pin()

            self.page_table[page_id] = frame_id
            self.replacer.record_access(frame_id)
            self.replacer.pin(frame_id)

            return frame.page

    def unpin_page(self, page_id: int, is_dirty: bool = False) -> None:
        """
        Giảm pin_count của page_id đi 1. Nếu is_dirty=True, đánh dấu page bẩn
        (cần flush trước khi evict). Khi pin_count về 0, page trở thành ứng viên
        có thể bị evict (đưa vào replacer).

        Raise PageNotFoundError nếu page_id không có trong buffer pool.
        """
        if page_id not in self.page_table:
            raise PageNotFoundError(
                f"page_id={page_id} không có trong buffer pool để unpin."
            )

        frame_id = self.page_table[page_id]
        frame = self.frames[frame_id]

        if is_dirty:
            frame.mark_dirty()

        frame.unpin()
        if not frame.is_pinned():
            self.replacer.unpin(frame_id)

    # ---------------------------------------------------------------------
    # Flush
    # ---------------------------------------------------------------------

    def flush_page(self, page_id: int) -> None:
        """Ghi page_id xuống disk ngay lập tức (bất kể có dirty hay không)."""
        if page_id not in self.page_table:
            raise PageNotFoundError(
                f"page_id={page_id} không có trong buffer pool để flush."
            )
        frame_id = self.page_table[page_id]
        frame = self.frames[frame_id]
        self.disk_manager.write_page(page_id, frame.page.get_data())
        frame.is_dirty = False

    def flush_all_pages(self) -> None:
        """Ghi toàn bộ page dirty trong buffer pool xuống disk (dùng khi shutdown/checkpoint)."""
        for page_id in list(self.page_table.keys()):
            frame_id = self.page_table[page_id]
            frame = self.frames[frame_id]
            if frame.is_dirty:
                self.disk_manager.write_page(page_id, frame.page.get_data())
                frame.is_dirty = False

    # ---------------------------------------------------------------------
    # New page / Delete page
    # ---------------------------------------------------------------------

    def new_page(self) -> Page:
        """
        Cấp phát 1 page mới (qua free_page_manager), trả về Page thô,
        đã zero toàn bộ, ở trạng thái pinned + dirty.
        Caller tự khởi tạo header phù hợp (HeapPage.init_new_page,
        InternalPage.init_new_page, LeafPage.init_new_page...).
        """
        frame_id = self._get_free_frame_or_evict()
        frame = self.frames[frame_id]

        new_page_id = self.free_page_manager.allocate_page()

        frame.reset(new_page_id)
        frame.pin()
        frame.mark_dirty()

        self.page_table[new_page_id] = frame_id
        self.replacer.pin(frame_id)

        return frame.page

    def delete_page(self, page_id: int) -> None:
        """
        Xoá page_id khỏi buffer pool và trả nó về free_page_manager để tái sử dụng.
        Yêu cầu page_id hiện không bị pin bởi ai (pin_count == 0).

        Raise PageNotFoundError nếu page không có trong pool.
        Raise BufferPoolFullError nếu page vẫn đang bị pin (không thể xoá).
        """
        if page_id not in self.page_table:
            raise PageNotFoundError(
                f"page_id={page_id} không có trong buffer pool để xoá."
            )

        frame_id = self.page_table[page_id]
        frame = self.frames[frame_id]

        if frame.is_pinned():
            raise BufferPoolFullError(
                f"Không thể xoá page_id={page_id}: vẫn còn đang bị pin "
                f"(pin_count={frame.pin_count})."
            )

        self.replacer.remove(frame_id)  # loại khỏi danh sách candidate của replacer nếu có
        del self.page_table[page_id]
        frame.reset()
        self.free_frame_list.append(frame_id)

        self.free_page_manager.free_page(page_id)

    # ---------------------------------------------------------------------
    # Internal helpers
    # ---------------------------------------------------------------------

    def _get_free_frame_or_evict(self) -> int:
        """
        Trả về 1 frame_id sẵn sàng để dùng: ưu tiên frame trống, nếu không còn
        thì evict 1 frame theo chính sách LRU. Nếu frame nạn nhân đang dirty,
        flush xuống disk trước khi tái sử dụng.

        Raise BufferPoolFullError nếu không có frame trống và cũng không có
        frame nào để evict (tất cả đều đang bị pin).
        """
        if self.free_frame_list:
            return self.free_frame_list.pop()

        victim_frame_id = self.replacer.victim()
        if victim_frame_id is None:
            raise BufferPoolFullError(
                "Buffer pool đã đầy và không có frame nào khả dụng để evict "
                "(tất cả các page đang bị pin)."
            )

        victim_frame = self.frames[victim_frame_id]
        if victim_frame.is_dirty:
            self.disk_manager.write_page(
                victim_frame.page.page_id, victim_frame.page.get_data()
            )

        del self.page_table[victim_frame.page.page_id]
        return victim_frame_id

    def shutdown(self) -> None:
        """Flush toàn bộ page dirty và đóng disk_manager, gọi khi tắt database."""
        self.flush_all_pages()
        self.disk_manager.shutdown()

    def __repr__(self) -> str:
        return (
            f"BufferPoolManager(pool_size={self.pool_size}, "
            f"pages_loaded={len(self.page_table)}, "
            f"free_frames={len(self.free_frame_list)})"
        )
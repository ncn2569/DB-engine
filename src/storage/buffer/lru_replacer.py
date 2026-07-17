from collections import OrderedDict


class LRUReplacer:
    """
    Attributes:
        _lru_list (OrderedDict): key=frame_id, value=None.
                                  Thứ tự trong dict thể hiện thứ tự truy cập gần đây:
                                  phần tử ở ĐẦU là ít được dùng gần đây nhất (LRU),
                                  phần tử ở CUỐI là mới được dùng gần đây nhất (MRU).
    """

    def __init__(self, num_frames: int):
        self.num_frames = num_frames
        self._lru_list: "OrderedDict[int, None]" = OrderedDict()

    def record_access(self, frame_id: int) -> None:
        """
        Đánh dấu frame_id vừa được truy cập - đưa nó lên vị trí "mới nhất" (MRU).
        Gọi khi 1 frame chuyển sang trạng thái unpinned (pin_count về 0) và có thể bị evict,
        hoặc khi 1 page unpinned được truy cập lại.
        """
        if frame_id in self._lru_list:
            self._lru_list.move_to_end(frame_id, last=True)
        else:
            self._lru_list[frame_id] = None

    def pin(self, frame_id: int) -> None:
        """
        Loại frame_id khỏi danh sách các ứng viên có thể evict.
        Gọi khi 1 frame được pin (không còn là ứng viên evict nữa).
        """
        self._lru_list.pop(frame_id, None)

    def victim(self):
        """
        Chọn ra 1 frame_id để evict (ít được dùng gần đây nhất) và loại nó
        khỏi danh sách theo dõi. Trả về None nếu không có frame nào để evict.
        """
        if not self._lru_list:
            return None
        frame_id, _ = self._lru_list.popitem(last=False)  # lấy phần tử đầu (LRU nhất)
        return frame_id

    def size(self) -> int:
        """Số lượng frame hiện đang là ứng viên có thể evict."""
        return len(self._lru_list)

    def __repr__(self) -> str:
        return f"LRUReplacer(candidates={list(self._lru_list.keys())})"
    
    def unpin(self, frame_id: int) -> None:
        """
        Frame có pin_count về 0 nên trở thành ứng viên evict.
        Đưa frame vào cuối danh sách, tức vị trí MRU.
        """
        self.record_access(frame_id)

    def remove(self, frame_id: int) -> None:
        """
        Xóa hoàn toàn frame khỏi metadata LRU.
        Dùng khi page bị delete hoặc frame được reset.
        """
        self._lru_list.pop(frame_id, None)
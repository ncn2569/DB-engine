
class ClockReplacer:
    MAX_USAGE_COUNT = 5 
    def __init__ (self, num_frames):
        self.num_frames = num_frames
        self._usage_counts: list[int] = [0] * num_frames
        self._evictable: list[bool] = [False] * num_frames
        self._clock_hand = 0
        self._evictable_count = 0 
           

    def _validate_frame_id(self, frame_id: int) -> None:
        if frame_id < 0 or frame_id >= self.num_frames:
            raise ValueError(
                f"frame_id={frame_id} nằm ngoài phạm vi "
                f"[0, {self.num_frames - 1}]."
            )
           
    def record_access(self, frame_id: int) -> None:
        self._validate_frame_id(frame_id)
        self._usage_counts[frame_id] = min(self._usage_counts[frame_id] + 1, self.MAX_USAGE_COUNT)

    def pin(self, frame_id:int) -> None:
        self._set_evictable(frame_id, False)

    def unpin(self, frame_id:int) -> None:
        self._set_evictable(frame_id, True)

    def _set_evictable(self, frame_id: int, value: bool) -> None:
        self._validate_frame_id(frame_id)
        if self._evictable[frame_id] == value:
            return

        self._evictable[frame_id] = value
        if value:
            self._evictable_count += 1
        else:
            self._evictable_count -= 1
    
    def victim(self):
        if self._evictable_count == 0:
            return None
        
        while True:
            frame_id = self._clock_hand
            self._clock_hand = (self._clock_hand + 1) % self.num_frames
            
            if not self._evictable[frame_id]:
                continue

            if self._usage_counts[frame_id] > 0:
                self._usage_counts[frame_id] -= 1
                continue
            # lúc này đã lấy ra rồi và reset lại
            self.remove(frame_id)
            return frame_id
        
    def remove(self, frame_id: int) -> None:
        """Xóa toàn bộ metadata khi frame bị delete/reset về trạng thái trống."""
        self._validate_frame_id(frame_id)

        if self._evictable[frame_id]:
            self._evictable_count -= 1

        self._evictable[frame_id] = False
        self._usage_counts[frame_id] = 0

    def size(self) -> int:
        """Số frame hiện có thể trở thành victim (pin_count == 0)."""
        return self._evictable_count

    def get_usage_count(self, frame_id: int) -> int:
        """Hàm quan sát trạng thái, hữu ích cho test và lúc học/debug."""
        self._validate_frame_id(frame_id)
        return self._usage_counts[frame_id]

    @property
    def clock_hand(self) -> int:
        return self._clock_hand
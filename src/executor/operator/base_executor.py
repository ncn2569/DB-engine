from abc import ABC, abstractmethod
from typing import Optional

from storage.record.tuple import Tuple
from storage.record.schema import Schema
from executor.executor_context import ExecutorContext


class BaseExecutor(ABC):
    """
    Attributes:
        context (ExecutorContext): cầu nối duy nhất xuống tầng storage.
    """

    def __init__(self, context: ExecutorContext):
        self.context = context

    # ------------------------------------------------------------------
    # Interface bắt buộc mọi executor con phải implement
    # ------------------------------------------------------------------

    @abstractmethod
    def init(self) -> None:
        """
        Chuẩn bị executor trước khi duyệt: mở TableIterator/IndexIterator,
        gọi init() xuống các executor con (nếu có), reset con trỏ nội bộ.

        Phải gọi lại được nhiều lần (ví dụ nested loop join gọi lại init()
        của executor bên phải cho mỗi row bên trái).
        """
        raise NotImplementedError

    @abstractmethod
    def next(self) -> Optional[Tuple]:
        """Trả về Tuple kế tiếp, hoặc None khi đã duyệt hết."""
        raise NotImplementedError

    @abstractmethod
    def output_schema(self) -> Schema:
        """Schema của Tuple mà executor này trả ra (có thể khác schema gốc
        của table, ví dụ sau Projection hoặc Join)."""
        raise NotImplementedError

    # ------------------------------------------------------------------
    # Vòng đời phụ - có default, không bắt buộc override
    # ------------------------------------------------------------------

    def end(self) -> None:
        """
        Dọn dẹp sau khi duyệt xong (đóng resource nếu có).

        Mặc định không làm gì, vì TableIterator/IndexIterator hiện tại đã
        tự unpin_page() ngay sau mỗi lần fetch, executor không giữ resource
        nào cần giải phóng tường minh. Executor nào thật sự giữ resource
        riêng (cache, con trỏ xuống executor con...) thì override lại.

        Không cần an toàn khi gọi nhiều lần như init() - chỉ nên gọi đúng
        1 lần, sau khi next() đã trả về None (hoặc khi hủy sớm nửa chừng).
        Executor có executor con (Filter, Projection, Join...) nên override
        để gọi end() xuống con, đảm bảo cả cây được dọn dẹp.
        """
        pass

    # ------------------------------------------------------------------
    # Python iterator protocol (tiện dùng for-loop)
    # ------------------------------------------------------------------

    def __iter__(self):
        self.init()
        return self

    def __next__(self) -> Tuple:
        row = self.next()
        if row is None:
            self.end()
            raise StopIteration
        return row

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}()"
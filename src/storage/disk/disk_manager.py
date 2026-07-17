"""
disk_manager.py
Chịu trách nhiệm duy nhất: đọc/ghi page thô (raw bytes) xuống file trên đĩa.
Không biết gì về nội dung bên trong page (slot, tuple...) - chỉ làm việc với
page_id <-> offset trong file và bytes có độ dài PAGE_SIZE.

Đây là layer thấp nhất, mọi I/O thật sự với hệ điều hành đều đi qua đây.
"""

import os
import threading

from storage.constants import PAGE_SIZE, INVALID_PAGE_ID
from storage.disk.file_header import FileHeader, HEADER_SIZE
from storage.errors import (
    DiskFullError,
    PageReadError,
    PageWriteError,
    CorruptedPageError,
)


class DiskManager:

    def __init__(self, db_file_path: str):
        self.db_file_path = db_file_path
        self._lock = threading.Lock()  # bảo vệ file handle khi có nhiều thread gọi đồng thời

        file_exists = os.path.exists(db_file_path)

        if not file_exists:
            with open(db_file_path, "w+b"):
                pass

        self._file = open(db_file_path, "r+b")

        if not file_exists or os.path.getsize(db_file_path) == 0:
            self._init_new_file()
        else:
            self._load_existing_file()
   
    # ---------------------------------------------------------------------
    # Khởi tạo / mở file
    # ---------------------------------------------------------------------

    def _init_new_file(self) -> None:
        """Tạo file header mới cho database rỗng."""
        self.page_size = PAGE_SIZE
        self.header = FileHeader(
            page_size=PAGE_SIZE,
            free_page_list_head=INVALID_PAGE_ID,
            num_pages=1,  # chỉ có page 0 (header)
            catalog_page_id=INVALID_PAGE_ID,
        )
        self._write_header()
        self._file.flush()
        os.fsync(self._file.fileno())

    def _load_existing_file(self) -> None:
        """Đọc header từ file đã tồn tại, validate và nạp thông tin."""
        self._file.seek(0)
        raw = self._file.read(HEADER_SIZE)
        if len(raw) < HEADER_SIZE:
            raise CorruptedPageError(
                f"File '{self.db_file_path}' quá ngắn để chứa header hợp lệ."
            )
        self.header = FileHeader.from_bytes(raw)
        self.page_size = self.header.page_size

    def _write_header(self) -> None:
        self._file.seek(0)
        self._file.write(self.header.to_bytes())

    # ---------------------------------------------------------------------
    # Đọc / ghi page
    # ---------------------------------------------------------------------

    def read_page(self, page_id: int) -> bytes:
        if page_id < 0 or page_id >= self.header.num_pages:
            raise PageReadError(
                f"page_id={page_id} nằm ngoài phạm vi file "
                f"(hiện có {self.header.num_pages} page)."
            )

        offset = page_id * self.page_size
        with self._lock:
            self._file.seek(offset)
            data = self._file.read(self.page_size)

        if len(data) != self.page_size:
            raise PageReadError(
                f"Đọc page_id={page_id} thiếu dữ liệu: "
                f"mong đợi {self.page_size} byte, đọc được {len(data)} byte."
            )
        return data

    def write_page(self, page_id: int, data: bytes) -> None:
        if len(data) != self.page_size:
            raise PageWriteError(
                f"Độ dài data ({len(data)} byte) không khớp page_size ({self.page_size} byte)."
            )
        if page_id < 0 or page_id >= self.header.num_pages:
            raise PageWriteError(
                f"page_id={page_id} nằm ngoài phạm vi file "
                f"(hiện có {self.header.num_pages} page)."
            )

        offset = page_id * self.page_size
        with self._lock:
            self._file.seek(offset)
            self._file.write(data)
            self._file.flush()
            os.fsync(self._file.fileno())

    # ---------------------------------------------------------------------
    # Mở rộng file (cấp phát page mới ở cuối file)
    # ---------------------------------------------------------------------

    def allocate_new_page(self) -> int:
        new_page_id = self.header.num_pages

        with self._lock:
            try:
                self._file.seek(new_page_id * self.page_size)
                self._file.write(b"\x00" * self.page_size)
                self._file.flush()
                os.fsync(self._file.fileno())
            except OSError as e:
                raise DiskFullError(f"Không thể mở rộng file để cấp phát page mới: {e}")

            self.header.num_pages += 1
            self._write_header()
            self._file.flush()
            os.fsync(self._file.fileno())

        return new_page_id

    # ---------------------------------------------------------------------
    # Header helpers (dùng bởi free_page_manager để cập nhật free_page_list_head)
    # ---------------------------------------------------------------------

    def get_free_page_list_head(self) -> int:
        return self.header.free_page_list_head

    def set_free_page_list_head(self, page_id: int) -> None:
        with self._lock:
            self.header.free_page_list_head = page_id
            self._write_header()
            self._file.flush()
            os.fsync(self._file.fileno())

    def get_num_pages(self) -> int:
        return self.header.num_pages

    # ---------------------------------------------------------------------
    # Header helpers (dùng bởi Catalog để tìm/ghi lại Catalog Page đầu tiên)
    # ---------------------------------------------------------------------

    def get_catalog_page_id(self) -> int:
        """
        Trả về page_id của Catalog Page đầu tiên.
        INVALID_PAGE_ID nếu database chưa từng khởi tạo catalog (mới tinh).
        """
        return self.header.catalog_page_id

    def set_catalog_page_id(self, page_id: int) -> None:
        """
        Ghi lại page_id của Catalog Page đầu tiên vào FileHeader.
        Chỉ cần gọi 1 LẦN DUY NHẤT khi Catalog được khởi tạo lần đầu trên
        1 database mới - các page catalog tiếp theo (nếu catalog phải mở
        rộng thêm page) được nối bằng next_page_id trong PageHeader, không
        cần cập nhật lại FileHeader mỗi lần.
        """
        with self._lock:
            self.header.catalog_page_id = page_id
            self._write_header()
            self._file.flush()
            os.fsync(self._file.fileno())

    # ---------------------------------------------------------------------
    # Đóng file
    # ---------------------------------------------------------------------

    def shutdown(self) -> None:
        """Đóng file an toàn, gọi khi tắt database."""
        with self._lock:
            if not self._file.closed:
                self._file.flush()
                os.fsync(self._file.fileno())
                self._file.close()

    def __del__(self):
        try:
            self.shutdown()
        except Exception:
            pass
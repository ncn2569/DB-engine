"""
| offset | field                | size |
|--------|----------------------|------|
| 0      | magic_number         | 4    |
| 4      | version              | 4    |
| 8      | page_size            | 4    |
| 12     | free_page_list_head  | 4    |
| 16     | num_pages            | 4    |
| 20     | catalog_page_id      | 4    |
| 24     | padding              | ...  |
"""

import struct

from storage.constants import (
    MAGIC_NUMBER,
    FILE_FORMAT_VERSION,
    PAGE_SIZE,
    INVALID_PAGE_ID,
)
from storage.errors import InvalidFileHeaderError

# format: 4 unsigned int (I) + 2 signed int (i) cho catalog_page_id, little-endian (<)
_HEADER_STRUCT_FORMAT = "<IIIiIi"
HEADER_SIZE = struct.calcsize(_HEADER_STRUCT_FORMAT)  # = 24 bytes


class FileHeader:
    """
    Đại diện cho header của file database, luôn nằm ở page 0.

    Attributes:
        magic_number (int): dùng để nhận diện đây có phải file db hợp lệ.
        version (int): version của file format, để sau này migrate nếu đổi layout.
        page_size (int): kích thước mỗi page trong file này (ghi lại lúc tạo file,
                          để tránh trường hợp constants.PAGE_SIZE bị đổi giữa các lần chạy
                          mà đọc nhầm file cũ).
        free_page_list_head (int): page_id của page đầu tiên trong danh sách free page.
                                    INVALID_PAGE_ID nếu chưa có free page nào.
        num_pages (int): tổng số page hiện có trong file (kể cả page 0 - header).
        catalog_page_id (int): page_id của Catalog Page đầu tiên (chuỗi page lưu
                                metadata table/index). INVALID_PAGE_ID nếu catalog
                                chưa được khởi tạo lần nào (database hoàn toàn mới).
    """

    def __init__(
        self,
        magic_number: int = MAGIC_NUMBER,
        version: int = FILE_FORMAT_VERSION,
        page_size: int = PAGE_SIZE,
        free_page_list_head: int = INVALID_PAGE_ID,
        num_pages: int = 1, 
        catalog_page_id: int = INVALID_PAGE_ID,
    ):
        self.magic_number = magic_number
        self.version = version
        self.page_size = page_size
        self.free_page_list_head = free_page_list_head
        self.num_pages = num_pages
        self.catalog_page_id = catalog_page_id

    def to_bytes(self) -> bytes:
        """Đóng gói header thành bytes để ghi xuống page 0."""
        packed = struct.pack(
            _HEADER_STRUCT_FORMAT,
            self.magic_number,
            self.version,
            self.page_size,
            self.free_page_list_head,
            self.num_pages,
            self.catalog_page_id,
        )
        # pad cho đủ page_size
        if len(packed) < self.page_size:
            packed += b"\x00" * (self.page_size - len(packed))
        return packed

    @classmethod
    def from_bytes(cls, data: bytes) -> "FileHeader":
        """
        Giải mã header từ bytes đọc lên (page 0).
        Raise InvalidFileHeaderError nếu magic_number hoặc version không hợp lệ.
        """
        if len(data) < HEADER_SIZE:
            raise InvalidFileHeaderError(
                f"Dữ liệu header quá ngắn: {len(data)} byte, cần ít nhất {HEADER_SIZE} byte."
            )

        magic_number, version, page_size, free_page_list_head, num_pages, catalog_page_id = (
            struct.unpack(_HEADER_STRUCT_FORMAT, data[:HEADER_SIZE])
        )

        header = cls(
            magic_number=magic_number,
            version=version,
            page_size=page_size,
            free_page_list_head=free_page_list_head,
            num_pages=num_pages,
            catalog_page_id=catalog_page_id,
        )
        header.validate()
        return header

    def validate(self) -> None:
        """Kiểm tra tính hợp lệ của header, raise InvalidFileHeaderError nếu sai."""
        if self.magic_number != MAGIC_NUMBER:
            raise InvalidFileHeaderError(
                f"Magic number không khớp: đọc được {hex(self.magic_number)}, "
                f"mong đợi {hex(MAGIC_NUMBER)}. File có thể không phải db hợp lệ hoặc bị hỏng."
            )
        if self.version != FILE_FORMAT_VERSION:
            raise InvalidFileHeaderError(
                f"Version không được hỗ trợ: {self.version}, "
                f"hiện tại chỉ hỗ trợ version {FILE_FORMAT_VERSION}."
            )
        if self.page_size <= 0:
            raise InvalidFileHeaderError(f"page_size không hợp lệ: {self.page_size}")

    def __repr__(self) -> str:
        return (
            f"FileHeader(magic_number={hex(self.magic_number)}, version={self.version}, "
            f"page_size={self.page_size}, free_page_list_head={self.free_page_list_head}, "
            f"num_pages={self.num_pages}, catalog_page_id={self.catalog_page_id})"
        )
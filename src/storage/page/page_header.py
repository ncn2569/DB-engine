"""
| offset | field               | size |
|--------|---------------------|------|
| 0      | page_type           | 1    |
| 1      | page_id             | 4    |
| 5      | lsn                 | 4    |
| 9      | num_slots           | 2    |
| 11     | free_space_pointer  | 2    |
| 13     | next_page_id        | 4    |
"""
    #BiiHHi

import struct

from storage.constants import INVALID_PAGE_ID, INVALID_LSN, PAGE_SIZE, PageType

_HEADER_FORMAT = "<BiiHHi"
PAGE_HEADER_SIZE = struct.calcsize(_HEADER_FORMAT)  # = 17 bytes


class PageHeader:
    def __init__(
        self,
        page_type: int = PageType.INVALID,
        page_id: int = INVALID_PAGE_ID,
        lsn: int = INVALID_LSN,
        num_slots: int = 0,
        free_space_pointer: int = PAGE_SIZE,
        next_page_id: int = INVALID_PAGE_ID,
    ):
        self.page_type = page_type
        self.page_id = page_id
        self.lsn = lsn
        self.num_slots = num_slots
        self.free_space_pointer = free_space_pointer
        self.next_page_id = next_page_id

    def to_bytes(self) -> bytes:
        return struct.pack(
            _HEADER_FORMAT,
            self.page_type,
            self.page_id,
            self.lsn,
            self.num_slots,
            self.free_space_pointer,
            self.next_page_id,
        )

    @classmethod
    def from_bytes(cls, data: bytes) -> "PageHeader":
        page_type, page_id, lsn, num_slots, free_space_pointer, next_page_id = struct.unpack(
            _HEADER_FORMAT, data[:PAGE_HEADER_SIZE]
        )
        return cls(
            page_type=page_type,
            page_id=page_id,
            lsn=lsn,
            num_slots=num_slots,
            free_space_pointer=free_space_pointer,
            next_page_id=next_page_id,
        )

    def __repr__(self) -> str:
        return (
            f"PageHeader(page_type={self.page_type}, page_id={self.page_id}, lsn={self.lsn}, "
            f"num_slots={self.num_slots}, free_space_pointer={self.free_space_pointer}, "
            f"next_page_id={self.next_page_id})"
        )
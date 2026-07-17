"""
slotted_page.py
Triển khai slotted-page layout - cấu trúc lưu trữ record có độ dài thay đổi
(variable-length) bên trong 1 page kích thước cố định.

Mỗi record được truy cập qua slot_id (không phải offset trực tiếp), giúp
RID = (page_id, slot_id) luôn ổn định kể cả khi record bị di chuyển vị trí
trong page (ví dụ sau compact() hoặc update record lớn hơn).

Slot entry (4 byte, xem constants.SLOT_ARRAY_ENTRY_SIZE):
    | offset (uint16) | length (uint16) |

Quy ước trạng thái slot:
    - offset > 0, length > 0            -> slot đang chứa record hợp lệ
    - offset == 0, length == TOMBSTONE  -> slot đã bị xoá (delete), có thể tái sử dụng
"""

import struct

from storage.constants import PAGE_SIZE, SLOT_ARRAY_ENTRY_SIZE, INVALID_SLOT_ID, PageType
from storage.page.page import Page
from storage.page.page_header import PageHeader, PAGE_HEADER_SIZE
from storage.errors import PageFullError, SlotNotFoundError, CorruptedPageError

_SLOT_FORMAT = "<HH"  # offset (uint16), length (uint16)
TOMBSTONE = 0xFFFF     # giá trị length đặc biệt đánh dấu slot đã bị xoá


class SlottedPage:
    """
    Bọc quanh 1 đối tượng Page thô, cung cấp API insert/get/delete/update
    record theo slot_id.

    Attributes:
        page (Page): buffer thô chứa dữ liệu thật sự.
        header (PageHeader): metadata được đọc/ghi từ 17 byte đầu của page.
    """

    def __init__(self, page: Page):
        self.page = page
        self.header = PageHeader.from_bytes(page.get_data())

    # ---------------------------------------------------------------------
    # Khởi tạo page mới (rỗng)
    # ---------------------------------------------------------------------

    @classmethod
    def init_new_page(cls, page: Page, page_type: int = PageType.INVALID) -> "SlottedPage":
        """
        Khởi tạo 1 page trống thành slotted page hợp lệ (dùng khi allocate page mới).

        page_type: loại page cụ thể (xem storage.constants.PageType), ghi vào
        byte đầu tiên của page. BẮT BUỘC caller (HeapPage, CatalogPage...) truyền
        đúng loại của mình, không dùng mặc định PageType.INVALID trong code thật.
        """
        header = PageHeader(
            page_type=page_type,
            page_id=page.page_id,
            num_slots=0,
            free_space_pointer=PAGE_SIZE,
        )
        page.write_bytes(0, header.to_bytes())
        instance = cls(page)
        instance.header = header
        return instance

    # ---------------------------------------------------------------------
    # Insert
    # ---------------------------------------------------------------------

    def insert_record(self, data: bytes) -> int:
        """
        Chèn 1 record vào page, trả về slot_id vừa cấp phát.
        Raise PageFullError nếu không đủ không gian trống (kể cả sau khi tự động compact).
        """
        record_size = len(data)

        reuse_slot_id = self._find_tombstone_slot()
        needs_new_slot = reuse_slot_id is None

        if not self._has_enough_space(record_size, needs_new_slot):
            self.compact()
            reuse_slot_id = self._find_tombstone_slot()
            needs_new_slot = reuse_slot_id is None
            if not self._has_enough_space(record_size, needs_new_slot):
                raise PageFullError(
                    f"Không đủ không gian trống trong page_id={self.page.page_id} "
                    f"để chèn record kích thước {record_size} byte "
                    f"(free_space={self.get_free_space()} byte)."
                )

        new_offset = self.header.free_space_pointer - record_size
        self.page.write_bytes(new_offset, data)

        if needs_new_slot:
            slot_id = self.header.num_slots
            self.header.num_slots += 1
        else:
            slot_id = reuse_slot_id

        self._write_slot_entry(slot_id, new_offset, record_size)
        self.header.free_space_pointer = new_offset
        self._flush_header()

        return slot_id

    # ---------------------------------------------------------------------
    # Get
    # ---------------------------------------------------------------------

    def get_record(self, slot_id: int) -> bytes:
        """Đọc record tại slot_id. Raise SlotNotFoundError nếu slot không hợp lệ hoặc đã xoá."""
        offset, length = self._read_slot_entry(slot_id)
        return self.page.read_bytes(offset, length)

    def is_slot_deleted(self, slot_id: int) -> bool:
        """Kiểm tra slot_id có tồn tại và đã bị đánh dấu xoá hay không."""
        self._validate_slot_id(slot_id)
        _, length = self._read_raw_slot_entry(slot_id)
        return length == TOMBSTONE

    # ---------------------------------------------------------------------
    # Delete
    # ---------------------------------------------------------------------

    def delete_record(self, slot_id: int) -> None:
        """
        Đánh dấu record tại slot_id là đã xoá (tombstone).
        Không thu hồi không gian ngay lập tức - chỉ thu hồi khi compact() được gọi.
        """
        self._validate_slot_id(slot_id)
        offset, length = self._read_raw_slot_entry(slot_id)
        if length == TOMBSTONE:
            raise SlotNotFoundError(
                f"slot_id={slot_id} trong page_id={self.page.page_id} đã bị xoá trước đó."
            )
        self._write_slot_entry(slot_id, 0, TOMBSTONE)
        self._flush_header()

    # ---------------------------------------------------------------------
    # Update
    # ---------------------------------------------------------------------

    def update_record(self, slot_id: int, new_data: bytes) -> None:
        """
        Cập nhật record tại slot_id, giữ nguyên slot_id (RID không đổi).
        - Nếu record mới <= kích thước cũ: ghi đè tại chỗ (có thể lãng phí ít không gian).
        - Nếu record mới lớn hơn: cấp phát vị trí mới trong page (giống insert),
          cập nhật lại slot entry để trỏ tới vị trí mới.
        Raise PageFullError nếu record mới lớn hơn và page không đủ chỗ (kể cả sau compact).
        """
        offset, old_length = self._read_slot_entry(slot_id)
        new_length = len(new_data)

        if new_length <= old_length:
            self.page.write_bytes(offset, new_data)
            self._write_slot_entry(slot_id, offset, new_length)
            self._flush_header()
            return

        extra_needed = new_length  # record sẽ được cấp phát ở vị trí mới hoàn toàn
        if not self._has_enough_space(extra_needed, needs_new_slot=False):
            self.compact()
            if not self._has_enough_space(extra_needed, needs_new_slot=False):
                raise PageFullError(
                    f"Không đủ không gian trong page_id={self.page.page_id} "
                    f"để cập nhật slot_id={slot_id} lên kích thước {new_length} byte."
                )

        new_offset = self.header.free_space_pointer - new_length
        self.page.write_bytes(new_offset, new_data)
        self._write_slot_entry(slot_id, new_offset, new_length)
        self.header.free_space_pointer = new_offset
        self._flush_header()

    # ---------------------------------------------------------------------
    # Compact - dồn vùng dữ liệu tuple để thu hồi không gian từ record đã xoá
    # ---------------------------------------------------------------------

    def compact(self) -> None:
        """
        Dồn lại vùng dữ liệu tuple (loại bỏ khoảng trống do record bị xoá/di chuyển
        để lại), không đổi thứ tự slot_id, chỉ cập nhật lại offset trong slot entry.
        """
        live_slots = []
        for slot_id in range(self.header.num_slots):
            offset, length = self._read_raw_slot_entry(slot_id)
            if length != TOMBSTONE:
                live_slots.append((slot_id, offset, length))

        live_slots.sort(key=lambda s: s[1], reverse=True)

        write_cursor = PAGE_SIZE
        for slot_id, old_offset, length in live_slots:
            data = self.page.read_bytes(old_offset, length)
            new_offset = write_cursor - length
            if new_offset != old_offset:
                self.page.write_bytes(new_offset, data)
            self._write_slot_entry(slot_id, new_offset, length)
            write_cursor = new_offset

        self.header.free_space_pointer = write_cursor
        self._flush_header()

    # ---------------------------------------------------------------------
    # Thông tin / helpers công khai
    # ---------------------------------------------------------------------

    def get_page_type(self) -> int:
        return self.header.page_type

    def get_free_space(self) -> int:
        """Số byte trống hiện có giữa slot array và vùng dữ liệu tuple."""
        slot_array_end = PAGE_HEADER_SIZE + self.header.num_slots * SLOT_ARRAY_ENTRY_SIZE
        return self.header.free_space_pointer - slot_array_end

    def get_num_slots(self) -> int:
        return self.header.num_slots

    def get_all_live_slot_ids(self) -> list:
        """Trả về danh sách slot_id còn sống (chưa bị xoá), theo thứ tự tăng dần."""
        result = []
        for slot_id in range(self.header.num_slots):
            _, length = self._read_raw_slot_entry(slot_id)
            if length != TOMBSTONE:
                result.append(slot_id)
        return result

    # ---------------------------------------------------------------------
    # Internal helpers
    # ---------------------------------------------------------------------

    def _has_enough_space(self, record_size: int, needs_new_slot: bool) -> bool:
        required = record_size + (SLOT_ARRAY_ENTRY_SIZE if needs_new_slot else 0)
        return self.get_free_space() >= required

    def _find_tombstone_slot(self):
        """Tìm 1 slot_id đã bị xoá để tái sử dụng, trả về None nếu không có."""
        for slot_id in range(self.header.num_slots):
            _, length = self._read_raw_slot_entry(slot_id)
            if length == TOMBSTONE:
                return slot_id
        return None

    def _slot_entry_offset(self, slot_id: int) -> int:
        return PAGE_HEADER_SIZE + slot_id * SLOT_ARRAY_ENTRY_SIZE

    def _validate_slot_id(self, slot_id: int) -> None:
        if slot_id < 0 or slot_id >= self.header.num_slots:
            raise SlotNotFoundError(
                f"slot_id={slot_id} không hợp lệ trong page_id={self.page.page_id} "
                f"(num_slots={self.header.num_slots})."
            )

    def _read_raw_slot_entry(self, slot_id: int):
        """Đọc slot entry mà không kiểm tra tombstone (dùng nội bộ)."""
        entry_offset = self._slot_entry_offset(slot_id)
        raw = self.page.read_bytes(entry_offset, SLOT_ARRAY_ENTRY_SIZE)
        offset, length = struct.unpack(_SLOT_FORMAT, raw)
        return offset, length

    def _read_slot_entry(self, slot_id: int):
        """Đọc slot entry, raise SlotNotFoundError nếu slot không hợp lệ hoặc đã xoá."""
        self._validate_slot_id(slot_id)
        offset, length = self._read_raw_slot_entry(slot_id)
        if length == TOMBSTONE:
            raise SlotNotFoundError(
                f"slot_id={slot_id} trong page_id={self.page.page_id} đã bị xoá."
            )
        return offset, length

    def _write_slot_entry(self, slot_id: int, offset: int, length: int) -> None:
        entry_offset = self._slot_entry_offset(slot_id)
        packed = struct.pack(_SLOT_FORMAT, offset, length)
        self.page.write_bytes(entry_offset, packed)

    def _flush_header(self) -> None:
        """Ghi lại PageHeader hiện tại vào 17 byte đầu của page."""
        self.page.write_bytes(0, self.header.to_bytes())

    def __repr__(self) -> str:
        return (
            f"SlottedPage(page_type={self.header.page_type}, page_id={self.page.page_id}, "
            f"num_slots={self.header.num_slots}, free_space={self.get_free_space()})"
        )
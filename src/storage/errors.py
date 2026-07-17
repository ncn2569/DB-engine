"""
errors.py
Định nghĩa các exception riêng cho storage engine, giúp phân biệt lỗi tầng storage
với lỗi tầng khác (query engine, catalog...) khi catch exception.
"""


class StorageError(Exception):
    """Base class cho mọi lỗi thuộc storage layer."""
    pass


# ---------- Disk layer ----------
class DiskFullError(StorageError):
    """Không còn dung lượng đĩa / không thể mở rộng file db."""
    pass


class PageReadError(StorageError):
    """Lỗi khi đọc page từ disk (I/O error, page_id ngoài phạm vi file...)."""
    pass


class PageWriteError(StorageError):
    """Lỗi khi ghi page xuống disk."""
    pass


class CorruptedPageError(StorageError):
    """Page đọc lên không hợp lệ (checksum sai, magic number sai...)."""
    pass


class InvalidFileHeaderError(StorageError):
    """File header không đúng định dạng (sai magic number, version không hỗ trợ...)."""
    pass


# ---------- Page / Slotted page layer ----------
class PageFullError(StorageError):
    """Không đủ không gian trống trong page để insert thêm record."""
    pass


class SlotNotFoundError(StorageError):
    """Truy cập vào slot_id không tồn tại hoặc đã bị xoá."""
    pass


class InvalidRecordError(StorageError):
    """Record dữ liệu không hợp lệ (giải mã thất bại, độ dài sai...)."""
    pass


# ---------- Buffer pool layer ----------
class BufferPoolFullError(StorageError):
    """Buffer pool đầy và không tìm được frame nào để evict (tất cả đều pinned)."""
    pass


class PageNotFoundError(StorageError):
    """Không tìm thấy page trong buffer pool khi cần unpin/flush."""
    pass


# ---------- Record layer ----------
class SerializationError(StorageError):
    """Lỗi khi serialize/deserialize tuple theo schema."""
    pass


class SchemaMismatchError(StorageError):
    """Dữ liệu không khớp với schema đã định nghĩa."""
    pass


# ---------- WAL / Recovery ----------
class LogWriteError(StorageError):
    """Lỗi khi ghi log record xuống WAL file."""
    pass


class RecoveryError(StorageError):
    """Lỗi xảy ra trong quá trình recovery (ARIES redo/undo)."""
    pass


class CheckpointError(StorageError):
    """Lỗi khi ghi hoặc khôi phục checkpoint."""
    pass
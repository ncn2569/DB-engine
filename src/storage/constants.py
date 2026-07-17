# ---- Page ----
PAGE_SIZE = 4096                # kích thước 1 page (byte), chuẩn giống OS page / DB truyền thống
INVALID_PAGE_ID = -1            # giá trị đại diện cho "không có page"

class PageType:
    INVALID = 0
    FREE_PAGE = 1
    TABLE_HEAP_PAGE = 2
    BPLUS_TREE_INTERNAL_PAGE = 3
    BPLUS_TREE_LEAF_PAGE = 4
    CATALOG_PAGE = 5

# ---- File header ----
MAGIC_NUMBER = 0x4D594442        # "MYDB" dạng hex, dùng để nhận diện file db hợp lệ
FILE_FORMAT_VERSION = 1

# ---- Buffer pool ----
BUFFER_POOL_SIZE = 128           # số lượng frame trong buffer pool (mỗi frame chứa 1 page)

# ---- Slotted page ----
SLOT_ARRAY_ENTRY_SIZE = 4        # bytes cho mỗi slot entry (offset + length nén trong 4 byte, hoặc tuỳ bạn thiết kế)

# ---- WAL ----
LOG_BUFFER_SIZE = 4096 * 4       # kích thước buffer ghi log trước khi flush xuống đĩa
INVALID_LSN = -1                 # Log Sequence Number không hợp lệ

# ---- RID ----
INVALID_SLOT_ID = -1

MAX_KEY_SIZE = 16   # số byte cố định dành cho MỖI cột trong composite key,
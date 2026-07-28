"""
executor_context.py
Context được truyền vào mọi Executor khi thực thi 1 câu query. Đây là cầu nối
duy nhất giữa tầng execution engine và tầng storage - Executor không được
import trực tiếp StorageEngine hay Catalog ở nơi khác, mà luôn đi qua
ExecutorContext để dễ mở rộng (transaction, lock manager...) về sau mà không
phải sửa lại từng executor.
"""

from storage.engine import StorageEngine
from storage.catalog.catalog import Catalog
from storage.index.index_manager import IndexManager


class ExecutorContext:
    """
    Attributes:
        storage_engine (StorageEngine): engine thật sự thao tác disk/buffer pool.
    """

    def __init__(self, storage_engine: StorageEngine):
        self.storage_engine = storage_engine

    @property
    def catalog(self) -> Catalog:
        return self.storage_engine.catalog

    @property
    def index_manager(self) -> IndexManager:
        return self.storage_engine.index_manager

    def __repr__(self) -> str:
        return f"ExecutorContext(storage_engine={self.storage_engine!r})"
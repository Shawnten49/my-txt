from __future__ import annotations

import threading


# Serializes book deletion with download task creation/claiming in this process.
BOOK_LIFECYCLE_LOCK = threading.RLock()


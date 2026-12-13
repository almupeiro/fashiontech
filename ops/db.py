"""One lock for every DuckDB connection opened by this process.

DuckDB refuses to open the same file twice in one process with different settings at the same
time (read-only with external access off, read-only with the fts extension, read-write for
ops.runs). The CLI never overlaps them, but the API serves requests in parallel threads.
Every connection is short (milliseconds) and LLM calls happen outside the lock, so waiting
for it is not noticeable.

A re-entrant lock, so code that already holds it can call helpers that take it again.
"""
import threading

DB_LOCK = threading.RLock()

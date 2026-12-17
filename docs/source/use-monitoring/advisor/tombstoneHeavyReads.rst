Reads meet many tombstones
--------------------------
A delete, a TTL that expires, or a write of ``null`` creates a tombstone. A read has to go over the tombstones of the rows and ranges it scans, even though it does not return them, until compaction removes them after ``gc_grace_seconds``. Reads that meet many tombstones use more CPU and memory, their latency grows, and they can time out.

Common causes:

* A queue-like data model, where rows are inserted and then deleted from the same partition.
* Writing ``null`` values, for example with prepared statements that bind every column.
* Short TTLs with a long ``gc_grace_seconds``.

What to do:

* Avoid queue-like patterns, or spread them over time-bucketed partitions.
* Leave columns unset in place of writing ``null``.
* Consider a time-window compaction strategy for TTL data, and a ``gc_grace_seconds`` that matches the repair schedule.

The finding counts the row and range tombstones that reads meet in the row cache, for every row the cache returns. The **Tombstones** section of the Detailed dashboard shows them by node, next to the tombstones read from SSTables.

Some range scans do not use BYPASS CACHE
----------------------------------------
A range scan reads a large part of a table, for example an analytics query or a full-table export. When the scan goes through the cache, it fills the cache with rows that are not read again and evicts the rows that the regular workload needs. The regular workload then reads from disk and its latency grows.

Add ``BYPASS CACHE`` to the scan queries:

.. code-block:: cql

   SELECT * FROM ks.tbl BYPASS CACHE;

The **Range scans** tab in the Optimization section of the CQL dashboard shows the range scans with and without ``BYPASS CACHE`` and the cache evictions.

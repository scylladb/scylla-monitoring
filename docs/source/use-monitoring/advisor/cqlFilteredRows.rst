ALLOW FILTERING queries drop most of the rows they read
-------------------------------------------------------
A query with ``ALLOW FILTERING`` reads rows and then drops those that do not match its condition. When most of the rows read are dropped, the query does a lot of work for each row it returns: it reads from disk and cache, uses CPU, and its latency grows with the number of rows it scans.

What to do:

* Restrict the query by the partition key, so it scans one partition and not the whole table.
* Create a table, a materialized view or a secondary index that is keyed by the column of the condition.

The **ALLOW FILTERING** tab in the Optimization section of the CQL dashboard shows the rows read and the share of them that is dropped.

Requests time out
-----------------
A read or a write times out when the coordinator does not get enough replica responses before the timeout set in ``read_request_timeout_in_ms`` or ``write_request_timeout_in_ms``. The client gets an error and usually retries, which adds more load to the replicas that were already slow.

Common causes:

* The cluster is overloaded: see :doc:`System overload <systemOverload>`.
* Large partitions, or reads that meet many tombstones: see :doc:`Reads meet many tombstones <tombstoneHeavyReads>`.
* A slow or failing node or disk.
* Contended lightweight transactions: see :doc:`Lightweight transactions are contended <lwtContention>`.

The **Timeouts and Errors** section of the Detailed dashboard shows the timeouts by node and shard, which helps to tell one slow node from a cluster-wide problem.

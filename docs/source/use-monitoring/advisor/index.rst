=================================
Common Issues and Recommendations
=================================

.. toctree::
   :glob:
   :maxdepth: 1
   :hidden:

   *

Some ways of using ScyllaDB hurt performance or availability even when the cluster itself is healthy.
Typical examples are queries that are not prepared, clients that are not token-aware, and consistency levels that cannot survive a node failure.

Scylla Monitoring Stack reports many of these situations in its alerts and dashboards.
Each page below explains one of them: what it means, why it matters, and how to fix it.

Client and driver
=================

* :doc:`Some queries are non-prepared <cqlNonPrepared>`
* :doc:`Some SELECT queries are non-paged <cqlNonPaged>`
* :doc:`Some queries are not token-aware <cqlNoTokenAware>`
* :doc:`CQL queries are not balanced among shards <nonBalancedcqlTraffic>`
* :doc:`Client connections are not balanced among shards <cqlConnectionImbalance>`
* :doc:`Prepared statements cache eviction <preparedCacheEviction>`

Queries and consistency
=======================

* :doc:`Some queries use ALLOW FILTERING <cqlAllowFiltering>`
* :doc:`Some range scans do not use BYPASS CACHE <cqlRangeScan>`
* :doc:`Some queries are logged batches <cqlMultiPartitionBatch>`
* :doc:`Some queries use Consistency Level: ALL <cqlCLAll>`
* :doc:`Some queries use Consistency Level: ANY <cqlCLAny>`
* :doc:`Some queries are not local to the datacenter <cqlNonLocalCL>`
* :doc:`Lightweight transactions are contended <lwtContention>`

Errors
======

* :doc:`Some operations failed due to unsatisfied consistency level <nodeCLErrors>`
* :doc:`Some operations failed on the replica side <nodeLocalErrors>`
* :doc:`Requests to strongly consistent tables fail <scRequestErrors>`
* :doc:`I/O Errors can indicate a node with a faulty disk <nodeIOErrors>`

Load
====

* :doc:`Heavy compaction <heavyCompaction>`
* :doc:`System overload <systemOverload>`

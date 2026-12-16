# Common Issues and Recommendations

Some ways of using ScyllaDB hurt performance or availability even when the cluster itself is healthy.
Typical examples are queries that are not prepared, clients that are not token-aware, and consistency levels that cannot survive a node failure.

Scylla Monitoring Stack reports many of these situations in its alerts and dashboards.
Each page below explains one of them: what it means, why it matters, and how to fix it.

## Client and driver

* [Some queries are non-prepared](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/cqlNonPrepared.md)
* [Some SELECT queries are non-paged](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/cqlNonPaged.md)
* [Some queries are not token-aware](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/cqlNoTokenAware.md)
* [CQL queries are not balanced among shards](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/nonBalancedcqlTraffic.md)
* [Client connections are not balanced among shards](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/cqlConnectionImbalance.md)
* [Prepared statements cache eviction](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/preparedCacheEviction.md)

## Queries and consistency

* [Some queries use ALLOW FILTERING](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/cqlAllowFiltering.md)
* [Some range scans do not use BYPASS CACHE](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/cqlRangeScan.md)
* [Some queries are logged batches](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/cqlMultiPartitionBatch.md)
* [Some queries use Consistency Level: ALL](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/cqlCLAll.md)
* [Some queries use Consistency Level: ANY](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/cqlCLAny.md)
* [Some queries are not local to the datacenter](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/cqlNonLocalCL.md)
* [Lightweight transactions are contended](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/lwtContention.md)

## Errors

* [Some operations failed due to unsatisfied consistency level](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/nodeCLErrors.md)
* [Some operations failed on the replica side](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/nodeLocalErrors.md)
* [Requests to strongly consistent tables fail](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/scRequestErrors.md)
* [I/O Errors can indicate a node with a faulty disk](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/nodeIOErrors.md)

## Load

* [Heavy compaction](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/heavyCompaction.md)
* [System overload](https://monitoring.docs.scylladb.com/master/use-monitoring/advisor/systemOverload.md)

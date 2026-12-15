Some queries are logged batches
-------------------------------
A logged batch promises that once it is written, all its statements are eventually applied. It does not isolate them: on different partitions, readers can see some statements applied before the others. To keep that promise for statements on different partitions, the coordinator first writes the batch to the batch log on other nodes, and only then applies it. This costs extra writes, and the batch is sent to a node that is not a replica of all its partitions.

What to do:

* When the statements are on one partition, the batch is applied as one mutation and has no such cost.
* When the statements are on different partitions and do not need to be applied together, send them as separate requests.
* Use an unlogged batch only for statements on the same partition.

The **Multi-partition batch** tab in the Optimization section of the CQL dashboard shows the batches by type and the number of statements per batch.

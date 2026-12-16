Client connections are not balanced among shards
------------------------------------------------
A shard-aware driver opens the same number of connections to every shard of a node, so that each request reaches the shard that owns the data. When one shard of a node holds many more connections than the other shards of that node, that shard does extra work: it accepts the requests and forwards them to the owning shard.

The usual causes are:

* A driver that is not shard aware. Use a ScyllaDB driver.
* A connection pool that is smaller than the number of shards of the node.
* A load balancer or NAT between the clients and the nodes. Use the shard-aware port (19042 by default, 19142 with TLS, or the port the cluster is configured with) so the driver can choose the shard. This works only when the load balancer or NAT keeps the client source port.

The **Unbalanced connections** tab in the Optimization section of the CQL dashboard shows the connections of each shard and the rate of new connections.

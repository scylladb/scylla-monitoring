Some queries are not local to the datacenter
--------------------------------------------
In a cluster with more than one datacenter, the consistency levels ``ONE`` and ``QUORUM`` count replicas in all datacenters. A ``QUORUM`` query can wait for replicas in a remote datacenter, and a ``ONE`` query can be served by one. The latency of such a query then includes the network round trip between the datacenters.

What to do:

* When the keyspace has replicas in the local datacenter and the application does not need a quorum across all datacenters, use ``LOCAL_ONE`` in place of ``ONE`` and ``LOCAL_QUORUM`` in place of ``QUORUM``. Clients that write in one datacenter and read in another can then miss recent writes.
* Configure the driver with a DC-aware load-balancing policy and set the local datacenter.

The **Cross DC** tab in the Optimization section of the CQL dashboard shows the queries by consistency level and the share of reads that each datacenter sends to another datacenter.

.. note:: The tab relies on the datacenter names in the Scylla Monitoring Stack (prometheus/scylla_servers.yml) to match the datacenter names of the cluster.

Reads go to another datacenter
------------------------------
In a cluster with more than one datacenter, a coordinator sends a read to replicas in another datacenter when the consistency level needs them, or when the client sends the query to a node in a datacenter that holds no replica of the data. The latency of such a read includes the network round trip between the datacenters, and the traffic between datacenters can be billed.

What to do:

* When the keyspace has replicas in the local datacenter and the application does not need a quorum across all datacenters, use ``LOCAL_ONE`` and ``LOCAL_QUORUM`` in place of ``ONE`` and ``QUORUM``. Clients that write in one datacenter and read in another can then miss recent writes. See :doc:`Some queries are not local to the datacenter <cqlNonLocalCL>`.
* Configure the driver with a DC-aware load-balancing policy and set the local datacenter, so the queries reach a coordinator in the datacenter of the client.

The **Cross DC** tab in the Optimization section of the CQL dashboard shows, for each datacenter, the share of the reads its coordinators send to other nodes that go to another datacenter. The finding computes one share for the whole cluster, so a datacenter with little traffic can show a high share in the tab while the finding does not fire. The dashboard decides whether to show the tab when it loads, from the whole time range. If the tab is missing after a short burst, load the dashboard with a time range that covers only the burst.

.. note:: The finding relies on the datacenter names in the Scylla Monitoring Stack (prometheus/scylla_servers.yml) to match the datacenter names of the cluster.

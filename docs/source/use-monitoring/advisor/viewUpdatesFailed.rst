View updates fail
-----------------
A write to a base table that has materialized views also updates its views. When the node cannot send a view update, because the view replicas are down, too slow, or overloaded, the update fails. A view with failed updates can stop matching its base table. When hints are enabled, hint replay sends a failed update to a remote view replica again. A failed update to a local view replica is not hinted, and stays missing until the view is rebuilt.

What to do:

* Check for overload of the nodes that hold the view: see :doc:`System overload <systemOverload>`.
* Check that all the view replicas are up.
* Lower the write rate to the base table, or spread it over time.
* If the view still does not match its base table after hint replay, or the failed updates are local, rebuild it: drop it and create it again. A repair of the view only syncs the view replicas with each other.

The **Failed View Updates** graph in the **Materialized Views - Replica** section of the Detailed dashboard shows the failed view updates by node.

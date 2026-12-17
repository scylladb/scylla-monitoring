Tombstone delete time is capped
-------------------------------
Each tombstone holds its local deletion time, the time of the node when the delete happened. The SSTable format stores that time as a 32-bit number of seconds, so a time after January 2038 cannot be stored and ScyllaDB caps it. The client timestamp of the delete, including one set with ``USING TIMESTAMP``, is stored apart and is never capped.

A capped tombstone can mean that the clock of a node is set far in the future.

What to do:

* Check the clocks of the nodes, and that they are synchronized, for example with NTP or chrony.
* Look for the ``Capping tombstone`` warnings in the ScyllaDB logs. They name the SSTable and the partition key.

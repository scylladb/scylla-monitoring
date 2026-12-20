Hints are written
-----------------
When a replica does not acknowledge a write in time, because it is down or too slow, the coordinator stores a hint and replays it to the replica later. Hints keep the replicas consistent after a short outage, but writing and replaying them adds load, and a replica that falls behind keeps getting more hints.

When hints are written while all the nodes are up, some nodes cannot keep up with the writes.

What to do:

* Check whether a node was down or restarting at the time.
* Look for a node that is slower than the others: high CPU, a slow disk, or a long compaction backlog.
* If all the nodes are busy, see :doc:`System overload <systemOverload>`.

The **Hints and Speculative Reads** section of the Detailed dashboard shows the hints written by node.

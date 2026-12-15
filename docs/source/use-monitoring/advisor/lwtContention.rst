Lightweight transactions are contended
--------------------------------------
A lightweight transaction (LWT) runs a Paxos round for its partition. When several clients run transactions on the same partition at the same time, the rounds interrupt each other and are retried. Each retry adds round trips, so the latency of the transactions grows and some of them time out.

What to do:

* Spread the transactions over more partitions, when the data model allows it.
* Send the transactions on one partition from one client, or one after the other.
* Use a regular write where the condition is not needed.

The **LWT contention** tab in the Optimization section of the CQL dashboard shows the contended transactions for reads and writes and the rate of all lightweight transactions.

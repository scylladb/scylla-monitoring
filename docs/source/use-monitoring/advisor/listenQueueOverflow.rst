Listen queue overflows
----------------------
When clients open connections faster than the node accepts them, the accept queue of the listening socket fills up and the kernel drops the new connection attempts. Clients retry with a backoff of seconds, so connecting takes longer, and drivers can report connection timeouts.

This usually happens when many clients connect at the same time, for example when an application restarts, or when a driver opens and closes connections in a loop.

The count covers every listening socket on the node, so another service that runs on the node, such as an agent or an exporter, can cause it too.

What to do:

* Make the application keep its connections open, and avoid creating a new driver session for each request.
* Spread the start of many clients over time.
* Check which service owns the overflowing socket, for example with ``ss -ltn``, which shows the accept queue of each listening socket.
* Check the accept queue limit of the overflowing socket: for a listening socket, the ``Send-Q`` column of ``ss -ltn`` shows it. The limit is the smaller of the backlog the service asks for and ``net.core.somaxconn``. If it equals ``net.core.somaxconn``, raise that kernel setting on the nodes. A socket gets its accept queue limit when the service starts listening, so the new value applies only after the service that owns the socket restarts. For ScyllaDB, that is a rolling restart of the nodes.

The **Listen queue overflows** graph of the CQL dashboard shows them by node.

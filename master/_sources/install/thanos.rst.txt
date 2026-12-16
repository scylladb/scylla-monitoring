Using Thanos as Data Source With Scylla Monitoring Stack
========================================================

Scylla-Monitoring uses `Prometheus <https://prometheus.io/>`_ for metrics collection, which works out-of-the-box, but Prometheus does have limitations.
`Thanos <https://thanos.io/>`_  is an opensource solution which when used on top of Prometheus, provides additional functionalities such as:

* High-availability.
* Horizontal scaling.
* Backup.

The benefit is that with Thanos' flexible design you can use some or all of these features depending on your requirements.

The rest of this document describes how to place Thanos in front of a multiple Prometheus servers and act as a Grafana datasource instead of Prometheus.
   

Using Thanos As a Prometheus Aggregator
---------------------------------------
There are a few reasons why you would need multiple Prometheus servers: if the total number of your time series reaches millions you can reach the limit of a single Prometheus server capacity.
Sometimes it is also useful to limit the traffic between data centers, so you can have a Prometheus server per DC.

Prometheus Configuration
^^^^^^^^^^^^^^^^^^^^^^^^^
We will assume you have two Prometheus servers running.

1. If you are running Prometheus using a container, you should use an **external** data directory, make sure it is reachable by other containers.
2. You will need to add the `--web.enable-lifecycle` flag to your Prometheus command-line option.

Thanos sidecar
^^^^^^^^^^^^^^^

The Thanos sidecar is an agent that read from a local Prometheus. Thanos uses a single docker container for different uses, the container would act
differently based on the command line it gets.
You will need a sidecar for each of your Prometheus servers.
A docker command looks like:

.. code-block:: shell

   docker run -d \
    -v /path/to/prom/dir:/data/prom:z \
    -p 10912:10912 \
    -p 10911:10911 \
    -i --name sidecar thanosio/thanos \
    sidecar \
    --grpc-address=0.0.0.0:10911 \
    --grpc-grace-period=1s \
    --http-address=0.0.0.0:10912 \
    --http-grace-period=1s \
    --prometheus.url=http://prometheus-ip:9090 \
    --tsdb.path=/data/prom

After you run the sidecar you should be able to reach it from your browser at: ``http://{ip}:10912``

Thanos query
^^^^^^^^^^^^
Thanos query is the aggregator, it expose a Prometheus like API and read from multiple thanos stores (in this case the Thanos stores are the sidecars).
You run Thanos query together with Scylla . Assuming that you have two sidecars running on IP addresses: `ip1` and `ip2`,
Start the container  by running: 

.. code-block:: shell

   docker run -d \
    -p 10903:10903 \
    -p 10904:10904 \
    --name thanos -- thanosio/thanos \
      query \
      --debug.name=query0 \
      --log.level=debug \
      --grpc-address=0.0.0.0:10903 \
      --grpc-grace-period=1s \
      --http-address=0.0.0.0:10904 \
      --http-grace-period=1s \
      --query.replica-label=prometheus \
      '--endpoint.sd-config={"endpoints": [{"address": "{ip1}:10911"}, {"address": "{ip2}:10911"}]}'

The endpoints can also be in a file, which Thanos re-reads every 5 minutes by default (``--endpoint.sd-config-reload-interval``).
Mount it into the container and pass ``--endpoint.sd-config-file`` instead:

.. code-block:: yaml

   endpoints:
     - address: "{ip1}:10911"
     - address: "{ip2}:10911"

After you run Thanos query, you can reach its HTTP server, the Prometheus-like API, in the above example at ``http://{ip}:10904``.
Port 10903 is its gRPC address, which other Thanos queries connect to.

Update Scylla Data source
^^^^^^^^^^^^^^^^^^^^^^^^^
The dashboards read from the Grafana data source named ``prometheus``. To have them read through Thanos, point that data source
at the Thanos query's HTTP port: edit ``grafana/datasource.yml`` and replace ``DB_ADDRESS`` with ``{ip}:10904``. The address must be
reachable from the Grafana container.

``grafana/datasource.yml`` is a template: each time the Scylla Monitoring Stack starts, it writes Grafana's data source file from it.
Restart the Scylla Monitoring Stack and the dashboards read through Thanos.

Thanos query started by start-all.sh
------------------------------------
``start-all.sh`` can run the sidecar and the Thanos query itself:

* ``--thanos-sc`` runs the sidecar next to Prometheus. It needs an external Prometheus data directory (``-d``).
* ``--thanos`` runs a Thanos query, with the local sidecar as its endpoint when ``--thanos-sc`` is set, and adds a Grafana data
  source named ``thanos`` that reads from it. ``--no-thanos-datasource`` stops writing that data source file,
  ``grafana/provisioning/datasources/thanos.yaml``, but does not remove one an earlier start wrote. To drop the data source,
  replace that file's content with the following and restart the stack with ``--no-thanos-datasource``, so the file is not
  written again. Deleting the file is not enough with a persistent Grafana (``-G``), which keeps provisioned data sources in its
  database:

  .. code-block:: yaml

     apiVersion: 1
     deleteDatasources:
     - name: thanos
       orgId: 1

  The dashboards keep reading from the ``prometheus`` data source.
* ``--local-thanos`` runs a Thanos query in front of the local sidecar, for a central Thanos query to connect to; see below.

With ``--thanos --thanos-sc`` or ``--local-thanos``, the query gets the local sidecar as an endpoint inline, with
``--endpoint.sd-config``. Thanos accepts only one of ``--endpoint.sd-config`` and ``--endpoint.sd-config-file``, so passing
either of them to that query with ``--param thanos,...`` or ``DOCKER_PARAMS["thanos"]`` stops it from starting. To add
endpoints, pass ``--endpoint``, which Thanos adds to the inline list. A query started with ``--thanos`` alone has no inline
endpoints, so it can take its own ``--endpoint.sd-config-file``.

Centralized Thanos query
------------------------
When one central Thanos query reads from many monitoring stacks, each stack runs its own Thanos query in front of its sidecar,
and the central query connects to that local query, not to the sidecar:

.. code-block:: text

   central Thanos query ──gRPC──► local Thanos query :10903 ──► sidecar :10911 ──► Prometheus
                                  (one per monitoring stack)

This works with the central query in its default mode, which reads the series from each local query. With
``--query.mode=distributed``, the central query also pushes the evaluation down to the local queries and only merges their results.

On each monitoring stack:

* Start it with ``--thanos-sc --local-thanos`` and an external Prometheus data directory (``-d``), without ``--thanos``: when
  both are given, ``--thanos`` wins and its query uses ``cluster`` as a replica label. Add ``--no-thanos-datasource`` when the
  stack's own Grafana does not need a ``thanos`` data source.
* Set ``--cluster-label`` to the name of the cluster the stack monitors, the same value as the ``cluster`` label of its targets.
  It is also set as the ``cluster`` external label of Prometheus, so the central query can tell the stacks apart. The local
  query does not use ``cluster`` as a replica label, so the label is kept. The sidecar replaces each series' ``cluster`` label
  with the external label, so a different value hides the series from queries for the cluster's name, and a stack that
  monitors more than one cluster cannot be used this way.

On the central query, use each stack's local query, ``{ip}:10903``, as an endpoint. With ``tls.enabled`` in the
:doc:`configuration file <config-file>`, the endpoint is ``{ip}:10911`` instead: traefik takes the central query's connections
on port 10911 and forwards them to ``tls.thanos_port``; set it to 10903 so they reach the local query. Traefik accepts only clients with a certificate signed by
``tls.ca_crt``, so give the central query a client certificate signed by that CA and start it with ``--grpc-client-tls-secure``,
``--grpc-client-tls-cert`` and ``--grpc-client-tls-key`` for that certificate, and ``--grpc-client-tls-ca`` set to the CA that
signed ``tls.server_crt``. The central query also checks that ``tls.server_crt`` names the address it connects to: with an
``{ip}`` endpoint, the certificate needs that IP address in its subject alternative names.

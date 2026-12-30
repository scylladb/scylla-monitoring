===============================
Install Scylla Monitoring Stack
===============================

This document describes the setup of Scylla Monitoring Stack, based on :ref:`API_Prometheus`.

The Scylla Monitoring Stack needs to be installed on a dedicated server, external to the Scylla cluster. Make sure the Scylla Monitoring Stack server has access to the Scylla nodes so that it can pull the metrics over the Prometheus API.

For evaluation, you can run Scylla Monitoring Stack on any server (or laptop) that can handle three Docker instances at the same time. For production, see recommendations below.

.. include:: min-prod-hw.rst

.. _monitoring-stack-prerequisites:

Prerequisites
-------------

* Follow the Installation Guide and install `docker`_ on the Scylla Monitoring Stack Server. This server can be the same server that is running Scylla Manager. Alternatively, you can :doc:`Deploy Scylla Monitoring Stack Without Docker </install/monitor-without-docker>`.
* If you have Prometheus or Grafana installed, confirm that your version is supported by the Scylla Monitoring Stack version you want to install. Refer to the table below.

.. _`docker`: https://docs.docker.com/install/

.. list-table:: Scylla Monitoring Stack Compatibility Matrix
   :widths: 33 33 33
   :header-rows: 1

   * - Scylla Monitoring Stack Version
     - Prometheus Version
     - Grafana Version
   * - 4.18
     - 3.17.0
     - 13.4.1
   * - 4.17
     - 3.16.0
     - 13.3.1
   * - 4.16
     - 3.12.0
     - 13.2.0
   * - 4.15
     - 3.11.3
     - 12.4.3
   * - 4.14
     - 3.9.1
     - 12.3.2
   * - 4.13
     - 3.8.1
     - 12.3.1
   * - 4.12
     - 3.5.0
     - 12.1.1
   * - 4.11
     - 3.4.1
     - 12.0.2
   * - 4.10
     - 3.3.1
     - 11.6.1
   * - 4.9
     - 3.1.0
     - 11.4.0
   * - 4.8
     - 2.53.1
     - 11.1.0
   * - 4.7
     - 2.50.1
     - 11.0.0
   * - 4.6
     - 2.48.1
     - 10.2.2
   * - 4.5
     - 2.47.1
     - 10.1.5
   * - 4.4
     - 2.44.0
     - 9.5.2
   * - 4.3
     - 2.42.0
     - 9.3.8
   * - 4.2
     - 2.41.0
     - 9.3.4
   * - 4.1
     - 2.38.0
     - 9.1.0
   * - 4.0
     - 2.34.0
     - 8.5.2
   * - 3.11
     - 2.32.0
     - 8.3.4
   * - 3.10
     - 2.32.0
     - 8.3.3
   * - 3.9.2
     - 2.29.1
     - 8.2.7
   * - 3.9
     - 2.29.1
     - 8.1.1
   * - 3.8
     - 2.27.1
     - 7.5.7
   * - 3.7
     - 2.25.2
     - 7.4.0
   * - 3.6
     - 2.18.1
     - 7.3.5
   * - 3.5
     - 2.18.1
     - 7.1.5
   * - 3.4
     - 2.18.1
     - 6.7.3

.. _docker-post-installation:

Docker Post Installation
------------------------

Docker post installation guide can be found `here`_

.. _`here`: https://docs.docker.com/install/linux/linux-postinstall/

.. note::

   Avoid running the container as root.

To avoid running docker as root, you should add the user you are going to use for Scylla Monitoring Stack to the Docker group.

1. Create the Docker group.

.. code-block:: sh

   sudo groupadd docker

2. Add your user to the docker group. Log out and log in again. The new group will be active for this user on next login.

.. code-block:: sh

   sudo usermod -aG docker $USER

3. Start Docker by calling:

.. code-block:: sh

   sudo systemctl enable docker

Install Scylla Monitoring Stack
-------------------------------

**Procedure**

1. Download and extract the latest `Scylla Monitoring Stack binary`_;.

.. _`Scylla Monitoring Stack binary`: https://github.com/scylladb/scylla-monitoring/releases

.. code-block:: sh
   :substitutions:

   wget https://github.com/scylladb/scylla-monitoring/archive/|version|.tar.gz
   tar -xvf |version|.tar.gz
   cd scylla-monitoring-|version|

As an alternative, you can clone and use the Git repository directly.

.. code-block:: sh
   :substitutions:

   git clone https://github.com/scylladb/scylla-monitoring.git
   cd scylla-monitoring
   git checkout |branch_version|

2. Start Docker service if needed

.. code-block:: sh

   sudo systemctl restart docker

Configure Scylla Monitoring Stack
---------------------------------

To monitor the cluster, Scylla Monitoring Stack (Specifically the Prometheus Server) needs to know the IP of all the nodes and the IP of the Scylla Manager Server (if you are using Scylla Manager).

This configuration can be done from files, or using the Consul_ api.

.. _Consul: https://www.consul.io/


Scylla Manager 2.0 and higher supports the Consul API.

Configure Scylla nodes from files
.................................


1. Create ``prometheus/scylla_servers.yml`` with the targets' IPs (the servers you wish to monitor).

.. note::
   It is important that the name listed in ``dc`` in the ``labels`` matches the datacenter names used by Scylla.
   Use the ``nodetool status`` command to validate the datacenter names used by Scylla.

For example:

.. code-block:: yaml

   - targets:
         - 172.17.0.2
         - 172.17.0.3
     labels:
         cluster: cluster1
         dc: dc1

.. note:: If you want to add your managed cluster to Scylla Monitoring Stack, add the IPs of the nodes as well as the cluster name you used when you `added the cluster`_ to Scylla Manager. It is important that the label ``cluster name`` and the cluster name in Scylla Manager match.

..  _`added the cluster`: https://manager.docs.scylladb.com/stable/add-a-cluster.html

*Using IPV6*

To use IPv6 inside scylla_server.yml, add the IPv6 addresses with their square brackets.

For example:

.. code-block:: yaml

   - targets:
         - "[2600:1f18:26b1:3a00:fac8:118e:9199:67b9]"
         - "[2600:1f18:26b1:3a00:fac8:118e:9199:67ba]"
     labels:
         cluster: cluster1
         dc: dc1

.. note:: For IPv6 to work, both scylla Prometheus address and node_exporter's `--web.listen-address` should be set to listen to an IPv6 address.


For general node information (disk, network, etc.) Scylla Monitoring Stack uses the ``node_exporter`` agent that runs on the same machine as Scylla does.
By default, Prometheus will assume you have a ``node_exporter`` running on each machine. If this is not the case, for example if Scylla runs in a container and the node_exporter runs on the host, you can override the ``node_exporter``
targets configuration file by creating an additional file and passing it with the ``-n`` flag.

.. note::
   By default, there is no need to create ``node_exporter_server.yml``. Prometheus will use the same targets it uses for
   Scylla and will assume you have a ``node_exporter`` running on each Scylla server.


If needed, you can set your own target file instead of the default ``prometheus/scylla_servers.yml``, using the ``-s`` for Scylla target files.

For example:

.. code-block:: yaml

   ./start-all.sh -s my_scylla_server.yml -d prometheus_data


Mark the different Data Centers with Labels.

As can be seen in the examples, each target has its own set of labels to mark the cluster name and the data center (dc).
You can add multiple targets in the same file for multiple clusters or multiple data centers.

The dashboards show one cluster at a time and select it by the ``cluster`` label, so every target file
(Scylla, ``node_exporter``, Scylla Manager agents and Vector Search) should use the same cluster name as the Scylla targets.
A target with no ``cluster`` label gets the name ``my-cluster``, which is also the ``genconfig.py`` default,
or the value of ``--cluster-label`` when you start the stack with that option. A target that has a ``cluster`` label is not changed.

You can use the ``genconfig.py`` script to generate the server file. For example:

.. code-block:: yaml

   ./genconfig.py -d myconf -dc dc1:192.168.0.1,192.168.0.2 -dc dc2:192.168.0.3,192.168.0.4

This will generate a server file for four servers in two datacenters server ``192.168.0.1`` and ``192.168.0.2`` in dc1 and ``192.168.0.3`` and ``192.168.0.4`` in dc2.

OR

The ``genconfig.py`` script can also use ``nodetool status`` to generate the server file using the ``-NS`` flag.

.. code-block:: yaml

   nodetool status | ./genconfig.py -NS

*Adding and removing nodes*

When you add a node to the cluster or remove one, update the Scylla target file (``scylla_servers.yml``, or the file
you set with ``-s``), and the ``node_exporter`` and Scylla Manager agent target files if you set them (with ``-n``
and ``--manager-agents``, or in the target directory). Remove a node that left the cluster from the file, or Prometheus
will keep trying to scrape it and fire a node-down alert. If you started the stack with ``--servers``, the target file
is generated from that list; change the list, run ``kill-all.sh`` with the same ``--stack`` and port options you
passed to ``start-all.sh``, and start the stack again instead.

If you started the stack with ``--target-directory``, the directory is mounted into the Prometheus container and
Prometheus picks up the changes on its own. There is no need to restart the Scylla Monitoring Stack.

.. note::
   Without ``--target-directory``, ``start-all.sh`` mounts each target file into the Prometheus container on its own.
   A tool that replaces the file instead of writing into it (for example ``sed -i`` or some editors) breaks that
   mount, and the container keeps seeing the old file. Edit the file in place to avoid this. If the file was already
   replaced, run ``kill-all.sh`` with the same ``--stack`` and port options you passed to ``start-all.sh``, then run
   ``start-all.sh`` again with its original options. Restarting the existing container (for example with
   ``docker restart``) keeps the old mount. Removing the containers deletes data that is kept inside them: Prometheus
   data without ``-d``, Grafana data without ``-G``, Loki data without ``-k`` and Alertmanager silences without ``-f``.


2. Connect to `Scylla Manager`_ by creating ``prometheus/scylla_manager_servers.yml``
If you are using Scylla Manager, you should set its IP and port in this file.

If you are not using Scylla Manager, do not create the file. When neither ``prometheus/scylla_manager_servers.yml``
nor ``scylla_manager_servers.yml`` in the Scylla Monitoring Stack directory exists, and no file is set with ``-N``,
the Scylla Monitoring Stack starts without the Scylla Manager dashboard and Prometheus does not scrape Scylla Manager
or its agents. With ``--target-directory`` or ``-L`` a missing file does not turn Scylla Manager off, use ``--no-manager`` there.
You can look at: ``prometheus/scylla_manager_servers.example.yml`` for an example.

..  _`Scylla Manager`: https://scylladb.github.io/scylla-manager/

For example if `Scylla Manager` host IP is `172.17.0.7` ``prometheus/scylla_manager_servers.yml`` would look like:

.. code-block:: yaml

   # List Scylla Manager end points

   - targets:
     - 172.17.0.7:5090

Note that you do not need to add labels to the Scylla Manager targets.

Configure Scylla nodes using Scylla-Manager Consul API
......................................................

Scylla Manager 2.0 has a Consul_ like API.

.. _Consul: https://www.consul.io/


When using the manager as the configuration source, there is no need  to set any of the files.
Instead you should set the scylla-manager IP from the command line using the `-L` flag.

For example:

.. code-block:: yaml

   ./start-all.sh -L 10.10.0.1


.. note::
   If you are running Scylla-Manager on the same host as Scylla-Monitoring you should use -l flag so that the localhost address
   will be available from within the container.

Connecting Scylla-Monitoring to ScyllaDB
........................................

Scylla-Monitoring version 3.5 and higher can read tables from a ScyllaDB node using CQL. If your ScyllaDB cluster is user/password protected (See `Scylla  Authorization`_) you should assign a user and password for the Scylla-Grafana connection.

.. _`Scylla  Authorization`: https://docs.scylladb.com/operating-scylla/security/enable-authorization/


You can limit the user to read only, currently it only read table from the system keyspace.

Use ``configure_scylla_datasource.py`` to set the connection, before or after you start the Scylla Monitoring Stack.
It needs Python 3 with ``PyYAML`` (``python3-yaml``). When Grafana is running, the script restarts it, and only it.

.. code-block:: shell

   ./configure_scylla_datasource.py --hosts 10.0.0.1,10.0.0.2 --user scylla_monitoring --password-file password.txt

An option changes its own setting, and the other settings stay as they are:

========================================= ==================================================================================
Option                                    What it sets
========================================= ==================================================================================
``--hosts``                               The nodes to connect to. Grafana reads only from nodes of their cluster.
                                          The default port is 9042, or 9142 with TLS; for another port use ``host:port``,
                                          with the same port for all the nodes
``--user``, ``--password-file``           The CQL user and password. ``--password-file -`` reads the password from stdin
``--no-login``                            Removes the user and password
``--ca``                                  The CA of the nodes' certificates, up to its self-signed root. It turns on TLS and
                                          the verification of the nodes: a node's certificate must be valid for its address
``--client-cert``, ``--client-key``       The client certificate and its key, for a cluster that requires client
                                          certificates (mTLS). It turns on TLS
``--tls on|off``, ``--tls-verify on|off`` Turn TLS, or the verification of the nodes, on or off
``--reset``                               Goes back to the default settings
``--stack``                               Configures a secondary stack, as in ``start-all.sh --stack``
``--no-restart``                          Only writes the files
========================================= ==================================================================================

For a cluster that requires client certificates:

.. code-block:: shell

   ./configure_scylla_datasource.py --hosts 10.0.0.1 --ca ca.crt --client-cert client.crt --client-key client.key

When the cluster authenticates by certificate (``CertificateAuthenticator``), the certificate gives the role, and no user and password are needed.

To rotate the credentials, run the script with the new ones only:

.. code-block:: shell

   ./configure_scylla_datasource.py --password-file new-password.txt
   ./configure_scylla_datasource.py --client-cert new-client.crt --client-key new-client.key

The script copies the certificates, so run it again when they change. Run it as the user that runs the Scylla Monitoring Stack.

You can also set the user and password when you start the stack, with the environment variables **SCYLLA_USER** and **SCYLLA_PSSWD**.
They replace all the connection settings, including the ones ``configure_scylla_datasource.py`` set, so use one of the two ways.
Without them, ``start-all.sh`` keeps the connection settings that are already there.

.. note:: It is best to use a dedicated user and password with limited privileges.


Use an external directory for the Prometheus data directory
...........................................................

The ``-d`` flag, places the Prometheus data directory outside of its container and by doing that makes it persistent.

.. note:: Specifying an external directory is important for systems in production. Without it,
          every restart of the monitoring stack will result in metrics lost.

If the directory provided does not exist, the ``start-all.sh`` script will create it. Note that you should avoid running docker as root, the ``start-all.sh`` script
will use the user permissions that runs it. This is important if you want to place the prometheus directory not under the user path but somewhere else, for example ``/prometheus-data``.

In that case, you need to create the directory before calling ``start-all.sh`` and make sure it has the right permissions for the user running the command.

Add Additional Prometheus Targets
....................................
There are situations where you would like to monitor additional targets using the Prometheus server of the monitoring stack.
For example, an agent that runs on a firewall server.
The Prometheus server reads its targets from a file, this file is generated from a template when calling ``start-all.sh``.
To add your targets you would need to edit the template file before calling ``start-all.sh``.

The template file is either ``prometheus/prometheus.yml.template`` if Prometheus reads the Scylla target from file, or ``prometheus/prometheus.consul.yml.template``
if Prometheus gets Scylla targets from the manager Consul API.

You can add a target at the end of the file, for example, the following example would read from a server with IP address 17.0.0.1 with a Prometheus port of 7000.


.. code-block:: yaml

    - job_name: 'myservice'
      # Override the global default and scrape targets from this job every 5 seconds.
      scrape_interval: 5s
      static_configs:
        - targets:
          - 17.0.0.1:7000




Start and Stop Scylla Monitoring Stack
--------------------------------------

Start
.....

.. code-block:: yaml

   ./start-all.sh -d prometheus_data


Stop
....

.. code-block:: yaml

   ./kill-all.sh


Accessing the `localhost`
.........................

The Prometheus server runs inside a Docker container if it needs to reach a target on the local- host: either Scylla or Scylla-Manager, it needs to use the host network and not the Docker network.
To do that run ./start-all.sh with the -l flag. For example:

.. code-block:: sh

   ./start-all.sh -l -d prometheus-data

Configure rsyslog on each Scylla node
.....................................
generates metrics and alerts from logs. To get full functionality, you should use rsyslog_. Scylla Monitoring Stack will act as an additional rsyslog server.
Scylla Monitoring Stack collects Scylla logs using Loki and generates metrics and alerts based on these logs.
To use this feature, you need to direct logs from each Scylla node to Loki.
The recommended method to do this is by using rsyslog_, where Scylla Monitoring Stack (Loki) acts as an additional rsyslog server.
.. note:: Scylla can send logs to more than one log collection service.

.. _rsyslog: https://www.rsyslog.com/



**Prerequisite**, make sure rsyslog is installed and running. If rsyslog is not installed, follow the installation instruction_.

.. _instruction: https://docs.rsyslog.com/doc/installation/index.html

Add scylla's rsyslog configuration file. Add the file: ``/etc/rsyslog.d/scylla.conf``.

If Scylla Monitoring Stack IP is 10.0.0.1, the file should look like

.. code-block:: sh

   if $programname ==  'scylla' then @@10.0.0.1:1514;RSYSLOG_SyslogProtocol23Format

Restart rsyslog for the configuration to take effect.

.. code-block:: sh


   systemctl restart rsyslog

Collect logs from ScyllaDB in Docker
....................................

To evaluate log collection with ScyllaDB in Docker, use Docker's syslog logging driver. Start Scylla Monitoring Stack first, then run ScyllaDB. If both run on the same host:

.. code-block:: sh

   docker run -d --name scylla \
     --log-driver syslog \
     --log-opt syslog-address=tcp://127.0.0.1:1514 \
     --log-opt syslog-format=rfc5424 \
     --log-opt tag=scylla \
     scylladb/scylla

If Scylla Monitoring Stack runs on another host, replace ``127.0.0.1`` with its IP.

.. note:: Use this setup for evaluation only. All the ScyllaDB log lines have the ``error`` severity, so alerts on warnings do not fire, and all the containers on a host share one ``instance`` label. In production, use rsyslog.

View Grafana Dashboards
-----------------------

Point your browser to ``your-server-ip:3000``

By default, anyone who can reach Grafana is an administrator, without logging in. This is for testing only. For production, set the admin password with ``-a``, and limit anonymous users with ``-Q Viewer`` or require a login with ``--disable-anonymous``.
See :ref:`securing-grafana`.

Iframe embedding is disabled by default. Use ``--allow-embedding``, set ``GF_SECURITY_ALLOW_EMBEDDING=true`` in the environment or in ``env.sh``, to enable it. Cross-origin embedding requires HTTPS.
See :doc:`start-all` for details.

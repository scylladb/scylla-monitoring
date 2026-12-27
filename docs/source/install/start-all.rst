The start-all.sh Command
========================

Scylla Monitoring Stack is container-based. The simplest way to configure and start the monitoring is with the `start-all.sh` command.

The `start-all.sh` script is a small utility that sets the dashboards and starts the containers with the appropriate configuration.

General Options
---------------

**-h, --help** Help, Print the help, and exit.

**--version** print the current Scylla-Monitoring stack version, and exit.

**-l** local. Use the host network. This is important when one of the containers needs access to an application that runs on the host.
For example, when Scylla Manager runs on the localhost next to the monitoring.
Because the monitoring applications run inside containers by default, their local IP address (127.0.0.1) is the container's local IP address.
You cannot use port mapping when using the ``-l`` flag

**-A bind-to-ip-address** Bind the listening-address to an explicit IP address.
It sets the address of the published ports, so with host network (``-l``), where no port is published, it is ignored
and the services listen on every interface of the host; ``start-all.sh`` warns about it.

**-D encapsulate docker param** Allows passing additional parameters to all the docker containers. For example, to start the monitoring containers with a specific network driver use -D "--net=network_name".

**--limit container,docker-param** Pass a Docker parameter to one container. The container is one of: prometheus, alertmanager, grafana, grafanarender, loki, promtail, alloy, sidecar, thanos, vmalert, datadog.
For example, ``--limit prometheus,--memory=8g``. A container's own setting takes precedence over the same setting in ``-D``.

**--volume container,src:dst** Mount a host path into one container, using the same container names as ``--limit``.

**--param container,flag** Add a command-line flag to the process inside one container, using the same container names as ``--limit``.

**--auto-restart** When set, Docker will automatically restart all the services inside the containers in case of a failure.

**--compose** Run the stack with Docker Compose: ``make_compose.py`` writes a ``docker-compose.yml`` file and an ``.env`` file for the same options, and runs ``docker compose up``. See :doc:`Docker Compose <docker-compose>`.

**--scrap scrap-interval** Allows changing Prometheus scrap interval.

**--quick-startup** When set, the script will not validate that each of the processes start correctly. The benefit is a quicker startup time. The lack of validation makes handling errors harder, use at your own risk.

**--alternator** When set, the monitoring stack starts with Alternator as the main dashboard.

**--archive /path/to/prometheus/data** Run the monitoring stack using downloaded data.

**--vector-search /path/to/vector-search/vector_search_servers.yml** Read metrics from a vector-search service machine. This will also include the
vector-search service dashboard. When used with --target-directory, the file path
is ignored and the file is expected to be named vector_search_servers.yml.

Grafana Related Commands
------------------------

**-G path/to/grafana data-dir** Use an external directory for the Grafana database.
This flag places the Grafana data directory outside of its container and, by doing that, makes it persistent.
This is only important if you are creating your own dashboards using the Grafana GUI and wish to keep them.
If not used, each run of the containers will clear all of Grafana's information.

**--no-manager** Run the stack without Scylla Manager: no manager dashboards, and Prometheus scrapes neither Scylla Manager nor its agents.
``NO_MANAGER=1`` in ``env.sh`` or the environment sets it as the default, which ``-M``, ``-N`` or ``-L`` on the command line overrides.
``--no-manager`` takes precedence over ``-M``, ``-N`` and ``-L``, and ``--no-manager`` and ``NO_MANAGER=1`` take precedence over what was recorded with an ``--archive``.
``-M none`` is a deprecated form of ``--no-manager``.

The stack also starts without Scylla Manager when no Scylla Manager target file is found: no ``-N``, and
neither ``prometheus/scylla_manager_servers.yml`` nor ``scylla_manager_servers.yml`` exists. A ``-M`` version
without a target file is ignored with a warning. With ``--target-directory`` or ``-L`` the stack starts with
Scylla Manager unless ``--no-manager`` is set, so a ``scylla_manager_servers.yml`` can be added to the target
directory while the stack is running.

**--p999** Record the 99.9th percentile latencies, in addition to the 99th. The rules are in ``prometheus/prom_rules_optional/p999.rules.yml``;
they add one series for each 99th percentile series, so on a cluster with many tables they add to the Prometheus load.
``P999=1`` in ``env.sh`` or the environment sets it as the default.

**-j dashboard** Allows adding dashboards to Grafana. Multiple parameters are supported.

**-c Grafana environment variable** Use this parameter to override Grafana's configuration settings.  The ``-c`` flag allows adding an environment variable to Grafana and, by doing so, alters its configuration.
How Grafana Configuration_ work. For example to enable the new navigation, you add -c 'GF_FEATURE_TOGGLES_ENABLE=newNavigation' to start-all.sh.

.. _Configuration: https://grafana.com/docs/grafana/latest/setup-grafana/configure-grafana/#override-configuration-with-environment-variables

When Grafana is behind a proxy under a path, set ``-c GF_SERVER_ROOT_URL=/the/path`` (or the full URL). The Grafana renderer
calls Grafana back directly, not through the proxy. Its callback URL carries that path only with
``-c GF_SERVER_SERVE_FROM_SUB_PATH=true``, when Grafana itself serves from the path; without it the proxy removes the path
and Grafana serves from ``/``. ``-A`` changes none of this: on the stack's network Grafana and the renderer reach each
other by container name, so image rendering works with ``-A 127.0.0.1`` and neither port is reachable from outside the host.


**-g Grafana port** Override the default Grafana port. This is done using port mapping. Note that port mapping does not work when using the host network.

**-a admin password** Set the password of the Grafana ``admin`` user (default: ``admin``). It does not change what anonymous users can do; see ``-Q`` and ``--disable-anonymous``.

**-Q Grafana anonymous role** Set the role of anonymous users, who use Grafana without logging in, to one of Admin, Editor, or Viewer. The default, Admin, is for testing only: it gives anyone who can reach Grafana administrator access, including to its data sources and service accounts. See :ref:`securing-grafana`.

**--disable-anonymous** Require users to log in to Grafana.

**--allow-embedding** Enable embedding Grafana dashboards in iframes. Sets the required cookie security settings for cross-origin embedding.

**--disable-embedding** Disable iframe embedding and use Grafana's default cookie security settings (``X-Frame-Options: deny``). This is the default.

Embedding Grafana Dashboards
^^^^^^^^^^^^^^^^^^^^^^^^^^^^

By default, iframe embedding is disabled. To enable it, use one of:

* The ``--allow-embedding`` command-line flag
* Environment variables (``GF_SECURITY_ALLOW_EMBEDDING``, ``GF_SECURITY_COOKIE_SECURE``, ``GF_SECURITY_COOKIE_SAMESITE``)
* An ``env.sh`` file in the monitoring directory (sourced by ``start-all.sh``)

Example ``env.sh``:

.. code-block:: shell

   GF_SECURITY_ALLOW_EMBEDDING=true

When embedding is enabled, the monitoring stack configures Grafana with:

.. code-block:: ini

   [security]
   allow_embedding = true
   cookie_secure = true
   cookie_samesite = none

These map to the following environment variables in the Grafana container:

.. code-block:: shell

   GF_SECURITY_ALLOW_EMBEDDING=true
   GF_SECURITY_COOKIE_SECURE=true
   GF_SECURITY_COOKIE_SAMESITE=none

When embedding dashboards on a different site, Grafana must be served over HTTPS. ``cookie_secure`` and ``cookie_samesite = none`` are required for cross-origin iframes in modern browsers.

To embed a dashboard:

.. code-block:: html

   <iframe src="https://your-grafana-host/d/d/<uid>/<slug>?orgId=1&kiosk"
           width="100%" height="600"></iframe>

Grafana LDAP support
^^^^^^^^^^^^^^^^^^^^
Grafana supports LDAP_ for authentication and authorization.

.. _LDAP: https://grafana.com/docs/grafana/latest/auth/ldap/

Use the ``-P`` flag to supply an LDAP configuration file.

**-P ldap-config-file**

With ``-P``, anonymous access is disabled.

.. _securing-grafana:

Securing Grafana for Production
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The default Grafana access settings are for testing only: anonymous users are administrators, and the password of the
``admin`` user is ``admin``. In production:

* Set the admin password, with ``-a`` or with ``GRAFANA_ADMIN_PASSWORD`` in ``env.sh``. Do it also when anonymous users
  are viewers, because the login page is still available to them. Grafana uses this password only when it creates its
  database; with an existing external Grafana directory (``-G``), change the password in Grafana.
* Limit anonymous users with ``-Q Viewer``, or require a login with ``--disable-anonymous``.
* Limit network access to the monitoring server, and serve Grafana over HTTPS, for example with a reverse proxy.
  When users reach Grafana only over HTTPS, set ``GF_SECURITY_COOKIE_SECURE=true`` in ``env.sh``.

For example, to let anonymous users only view the dashboards:

.. code-block:: shell

   ./start-all.sh -a <admin-password> -Q Viewer

The stack hides the Grafana version from anonymous users, does not load user avatars from Gravatar, and does not offer to
publish snapshots to an external server. To change one of these, set ``GF_AUTH_ANONYMOUS_HIDE_VERSION``,
``GF_SECURITY_DISABLE_GRAVATAR`` or ``GF_SNAPSHOTS_EXTERNAL_ENABLED`` in ``env.sh``.

See Grafana's `security hardening guide`_ for more options.

.. _`security hardening guide`: https://grafana.com/docs/grafana/latest/setup-grafana/configure-security/configure-security-hardening/

Prometheus Related Commands
---------------------------

**-d path/to/data-dir** Use an external directory for the Prometheus data directory.
This flag places the Prometheus data directory outside of its container and by doing that makes it persistent.

.. note:: Specifying an external directory is important for systems in production. Without it,
          every restart of the monitoring stack will result in metrics lost.

**-p prometheus-port** Override the default Prometheus port, this is done using port mapping, note that port mapping does not work when using the host network.

**-b command-line options** Allow adding command-line options that will be passed to the Prometheus server.

**-s scylla-target-file** Specify the location of the Scylla target files. This file contains the IP addresses of the Scylla nodes.

**-n node-target-file** Scylla Monitoring Stack collects OS metrics (Disk, network, etc.) using an agent called node_exporter. By default, Scylla Monitoring Stack assumes that there is a node_exporter running beside each Scylla node, for situations that this is not the case, for example, Scylla runs inside a container and the relevant metrics are of the host machine, it is possible to specify a target file for the node_exporter agents. 

**-N manager target file** Specify the location of the Scylla Manager target file.

**-R prometheus-alert-file** By default Prometheus alert rules are found in ``prometheus.rules.yml`` in the ``prometheus`` directory. The ``-R`` flag allows specifying a different location: a rule file, or a directory of rule files.

**-L manager-address** Using Scylla Manager **Consul** API to resolve the servers' IP address. When using this option, Prometheus will ignore the target files even if they are explicitly passed in the command line.

**--evaluation-interval duration** Override the default recording rules evaluation-interval.

**--no-cas** An optimization for users who do not use cas, Prometheus will drop all cas related metrics while scrapping

**--no-cdc** An optimization for users who do not use cdc, Prometheus will drop all cdc related metrics while scrapping

**--target-directory** Bind a target directory instead of specific files.
This is safer when replacing files while a container is running.
When using this option, the following files need to be added explicitly:
scylla_servers.yml, node_exporter_servers.yml, scylla_manager_agents.yml,
scylla_manager_servers.yml, and vector_search_servers.yml (if using the vector service).


Prometheus Retention Period
^^^^^^^^^^^^^^^^^^^^^^^^^^^
Prometheus retention period is set for two weeks by default. A common request is how to set it to something else.
It is also an opportunity to demonstrate how to set a Prometheus specific command line option.
Prometheus storage configuration is covered here_.

.. _here: https://prometheus.io/docs/prometheus/latest/storage/#operational-aspects

For example to set the retention time to 30 days add ``-b "--storage.tsdb.retention.time=30d"`` to the ``start-all.sh`` command

Alert Manager
-------------

The Alertmanager handles the alerts and takes the following parameters:

**-m alertmanager-port** Override the default Alertmanager port, this is done using port mapping, note that port mapping does not work when using the host network.

**-r alert-manager-config** By default, the Alertmanager takes its configuration from ``rule_config.yml`` in the ``prometheus`` directory. The ``-r`` flag overrides it with another file, or with a directory that holds ``config.yml``.

**-C alertmanager-commands** Allows adding an arbitrary command line to the alertmanager container starting command.

Loki
----

Loki stores the logs the Scylla nodes send and raises alerts from them; Grafana Alloy (or Promtail) receives the logs and passes them to Loki.
Each option can also be set with the named variable, in the environment or in ``env.sh``; the command line takes precedence.

**--log-collector alloy|promtail|none** The log collector that feeds Loki, Alloy by default. ``none``, or ``--no-log-collector``, runs neither Loki nor a collector. Variable: ``LOG_COLLECTOR``.

**-k path/to/loki-data-dir** Use an external directory for the logs Loki stores. Without it the logs are kept inside the container and are lost when the container is removed. Variable: ``LOKI_DIR="-k path/to/loki-data-dir"``.

**--loki-rules-dir path/to/rules-dir** The directory of the Loki alert rule files, ``loki/rules/scylla`` by default.
Loki loads every rule file in the directory, whatever its name, and reads the directory again about once a minute, so a changed file needs no restart.
Files in subdirectories are not loaded. An empty directory means no Loki alerts. Variable: ``LOKI_RULE_DIR``.

**--no-syslog-hostname-instance** Label each log line with the address its sender connects from, always.
By default, when the hostname of a syslog message is an IP address, that address is the ``instance`` label instead,
so nodes that send their logs through a proxy, as traefik on a monitor with TLS, keep their own ``instance``.
The hostname is set by the sender, so a host that can reach the syslog port can label its lines as another node;
set this option when no node sends through a proxy. Applies to Alloy and Promtail. There is no variable for it.

**--loki-retention duration** How long Loki keeps the logs, for example ``24h``, ``7d`` or ``2w``. The default is ``24h``, and ``0s`` keeps the logs forever. Write the units from the largest to the smallest (``1d12h``, not ``12h1d``). Variable: ``LOKI_RETENTION``.

**--cluster-label label** The cluster the monitor serves. Besides the label it sets in Prometheus, it sets the ``cluster`` label on the alerts Loki sends, so an Alertmanager that receives alerts of many clusters can tell them apart. Variable: ``CLUSTER_LABEL``.

**--loki-port port** Override the default Loki port (3100).

The rules that come with the stack fire once per node and module: the alert names the node, and the log lines hold the details.
The text of a log line is not a label, as each distinct label value makes another Loki stream; to match it, filter the line, for example ``{app="scylla", module="compaction"} |= "quarantine"``.

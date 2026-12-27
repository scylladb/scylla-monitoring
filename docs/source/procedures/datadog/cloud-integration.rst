=============================================
ScyllaDB Cloud Monitoring Datadog Integration
=============================================

ScyllaDB Cloud runs a Prometheus server for each cluster. The ScyllaDB Cloud Prometheus Proxy exposes that Prometheus server over HTTPS, protected by a token.
The Datadog agent runs on your server and reads the metrics from the Prometheus Proxy. You do not need to run your own Prometheus server.

.. image:: cloud-datadog.png

To allow the Datadog agent to read the metrics, enable the Prometheus Proxy: in the ScyllaDB Cloud console, choose `Enable Cluster Metrics <https://cloud.docs.scylladb.com/stable/operate/cloud-prom-proxy.html>`_ for your cluster.

The integration consists of:

1. Installing and configuring the Datadog Agent.
2. Loading ScyllaDB dashboard to Datadog.
3. Optionally load Monitor (Alerts).

ScyllaDB Monitoring Datadog Integration Overview
================================================
A typical ScyllaDB cluster generates thousands of metrics, sometimes even tens of thousands.
The sheer number of metrics is too much for Datadog.

Instead of letting the Datadog agent scrape all metrics, the ScyllaDB Cloud Prometheus server marks a small subset of metrics with a label, and the Datadog agent reads only those through the Prometheus Proxy.

Install And configure the Datadog Agent
=======================================

Start by installing the Datadog Agent, following the `Installation <https://docs.datadoghq.com/agent/>`_ guide.
The Datadog agent should run on a machine that can reach the ScyllaDB Cloud Prometheus Proxy over HTTPS.

Once the Datadog agent is working, download the configuration file :download:`conf.yaml <cloud-conf.yaml>` move it to: /etc/datadog-agent/conf.d/prometheus.d/conf.yaml


Edit the file. You must replace the cluster id (CLUSTER_ID) and the token (TOKEN).
In the ScyllaDB Cloud console, click **Setup** next to **CLUSTER METRICS** to get the Prometheus Proxy configuration: the cluster id is in its ``metrics_path`` and the token is its ``bearer_token``.

Post configuration
^^^^^^^^^^^^^^^^^^
Restart the agent based on your installation. ScyllaDB metrics should be visible in Datadog.


.. note::  By default, Datadog will not scrap per-shard metrics. To enable per-shard metrics, edit the conf.yaml file and replace dd=~"1" with dd=~"1|2"

Upload the Dashboard
====================
Download the dashboard file :download:`dashboard.json <dashboard.json>`.
Create a new dashboard in Datadog and choose **Screenboard** as the dashboard type. The dashboard uses a free-form layout, so importing it to another type fails.
Open the new dashboard, click **Configure**, choose **Import dashboard JSON**, and import the file you downloaded.

Using the Dashboard
===================
We created a Datadog dashboard that resembles the Grafana dashboards.

.. image:: datadog.png

The dashboard contains some specific filtering and perspectives:
First, you can choose between shard, instance, dc, or cluster view.
This will aggregate the metrics in the graphs accordingly.
Second, you can filter to see specific shards, nodes, or DCs.

.. note::  Pay attention that some of the combinations are conflicting. For example, you cannot filter by DC when looking at a cluster view. If no data displayed, remove the filters first.

Adding Monitor
==============
Alerts in Datadog called Monitor. Download the monitor file :download:`monitor.json <monitor.json>`. Go to the Monitor section in datadog and import the json.

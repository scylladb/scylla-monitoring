# Tests

Run all tests from anywhere in the repository:

```
tests/run.sh
```

Run some of them, with their paths relative to the repository root:

```
tests/run.sh tests/test_make_dashboards_layout.py
```

`tests/test_loki.py`, `tests/test_thanos.py` and
`tests/test_scylla_datasource_e2e.py` start real servers with docker and take a
minute, so `tests/run.sh` runs them only when they are given.
They need docker and the images at the versions `versions.sh` sets:
`grafana/loki` for the Loki test, `thanosio/thanos` and `prom/prometheus` for
the Thanos test; the datasource test needs the Grafana, Prometheus and
Alertmanager images, and `scylladb/scylla:2026.2` or the version in
`SCYLLA_VERSION`. Without them, a test is skipped:

```
tests/run.sh tests/test_loki.py tests/test_thanos.py tests/test_scylla_datasource_e2e.py
```

`tests/test_thanos.py` needs ports 10903, 10904, 10912, 10991 and 10992
free: `start-thanos.sh` always publishes the first two, 10912 is the default
HTTP port of the sidecar, and the test gives the sidecar the last two.

Each test is a standalone Python 3 script with plain `assert`s; it exits
non-zero when a check fails, and 77 when it is skipped. A test changes to
the repository root before importing the module it tests, so it also runs
directly:

```
python3 tests/test_make_dashboards_layout.py
```

## Adding a test

- Name it `tests/test_<what it tests>.py`; `run.sh` picks it up.
- Start it the way the existing tests do, so it imports from the repository
  root and reads files relative to it:

  ```python
  ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
  os.chdir(ROOT)
  sys.path.insert(0, ROOT)
  ```

- Put the data it reads in `tests/data/<test name>/`.

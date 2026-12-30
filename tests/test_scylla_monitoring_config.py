#!/usr/bin/env python3
# Checks scylla_monitoring_config.py: parse, normalize, render, validate and
# status. The rendered example is compared with the golden files in
# tests/data/scylla_monitoring_config/; UPDATE_GOLDEN=1 rewrites them.
# Run: python3 tests/test_scylla_monitoring_config.py
import contextlib
import copy
import glob
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import yaml

import scylla_monitoring_config as smc

GOLDEN = os.path.join(ROOT, "tests", "data", "scylla_monitoring_config")
EXAMPLE = os.path.join(ROOT, "scylla-monitoring.example.yaml")
DIRS = smc.Dirs("/srv/monitoring")


def example():
    return smc.load(EXAMPLE)


def rejected(fn, *args):
    try:
        fn(*args)
    except smc.ConfigError as e:
        return e.args[0]
    raise AssertionError("not rejected")


def write_config(directory, cfg):
    path = os.path.join(directory, "config.yaml")
    with open(path, "w") as f:
        yaml.safe_dump(cfg, f)
    return path


def with_extra(*flags):
    cfg = example()
    cfg["stack"]["extra_flags"] = list(flags)
    return smc.normalize(cfg, DIRS)


def values(argv, opt):
    return [argv[i + 1] for i, w in enumerate(argv[:-1]) if w == opt]


def tree(directory):
    files = {}
    for base, _, names in os.walk(directory):
        for name in names:
            path = os.path.join(base, name)
            with open(path) as f:
                files[os.path.relpath(path, directory)] = f.read()
    return files


def test_golden():
    argv, env = smc.normalize(example(), DIRS)
    with tempfile.TemporaryDirectory() as tmp:
        smc.render(example(), tmp)
        rendered = tree(tmp)
        # git keeps no 0600, so the mode is checked here and not in the golden files
        assert os.stat(os.path.join(tmp, "certs/server.key")).st_mode & 0o777 == 0o600
    args_text = "\n".join(argv) + "\n"
    env_text = "\n".join(sorted(env)) + "\n"
    if os.environ.get("UPDATE_GOLDEN"):
        subprocess.run(["rm", "-rf", GOLDEN], check=True)
        for name, text in rendered.items():
            smc.write_file(os.path.join(GOLDEN, "staging", name), text)
        smc.write_file(os.path.join(GOLDEN, "start-all.args"), args_text)
        smc.write_file(os.path.join(GOLDEN, "environment"), env_text)
    assert open(os.path.join(GOLDEN, "start-all.args")).read() == args_text
    assert open(os.path.join(GOLDEN, "environment")).read() == env_text
    assert rendered == tree(os.path.join(GOLDEN, "staging"))


def test_option_table_matches_start_all():
    text = open("start-all.sh").read()
    long_options = set(re.findall(r"^\s*(--[a-z0-9-]+)\)", text, re.M)) | {"--compose"}
    assert long_options == {o for o in smc.OPTIONS if o.startswith("--")}, \
        long_options ^ {o for o in smc.OPTIONS if o.startswith("--")}
    spec = re.search(r"getopts '(:?[^']+)' option", text).group(1).lstrip(":")
    short = {"-" + m.group(1): bool(m.group(2)) for m in re.finditer(r"([A-Za-z])(:?)", spec)}
    assert short == {o: v[0] for o, v in smc.OPTIONS.items() if not o.startswith("--")}


def test_extra_flags_precedence():
    argv, _ = with_extra("-b --storage.tsdb.retention.time=60d", "-c GF_SERVER_ROOT_URL=https://other",
                         "-v 2025.4", "--no-loki")
    assert values(argv, "-b") == ["--storage.tsdb.retention.time=60d", "--web.external-url=https://example.com/prometheus",
                                  "--web.route-prefix=/"]
    assert "GF_SERVER_ROOT_URL=https://other" in values(argv, "-c")
    assert "GF_USERS_DEFAULT_THEME=light" in values(argv, "-c")
    assert values(argv, "-v") == ["2025.4"]
    assert values(argv, "--log-collector") == ["none"]


def test_docker_settings_once_per_container():
    argv, _ = with_extra("-D '--net=host --memory 2g'", "-D --network=monitor-net",
                         "--limit grafana,--memory=1G", "--limit grafana,--cpus=2", "--limit grafana,-m=3G",
                         "--limit prometheus,--memory=4G",
                         "--volume grafana,/a:/etc/x", "--volume grafana,/b:/etc/x:ro",
                         "--param prometheus,--query.timeout=1m", "--param prometheus,--query.timeout=2m")
    assert values(argv, "-D") == ["--restart=unless-stopped", "--network=monitor-net", "--memory 2g"]
    assert values(argv, "--limit") == ["grafana,-m=3G", "grafana,--cpus=2", "prometheus,--memory=4G"]
    assert values(argv, "--volume") == ["grafana,/b:/etc/x:ro"]
    assert values(argv, "--param") == ["prometheus,--query.timeout=2m"]


def test_extra_flags_rejected():
    assert "unknown option --nope" in rejected(with_extra, "--nope")
    assert "set by the watcher" in rejected(with_extra, "-s other.yml")
    assert "needs a value" in rejected(with_extra, "-v")


def test_extra_flags_getopts_forms():
    argv, _ = with_extra("-lv2025.4")
    assert "-l" in argv and values(argv, "-v") == ["2025.4"]


def test_secrets():
    cfg = example()
    cfg["stack"]["extra_flags"] = ["-a from-extra"]
    argv, env = smc.normalize(cfg, DIRS)
    assert "from-extra" not in argv and "-a" not in argv
    assert env == {"GRAFANA_ADMIN_PASSWORD": "from-extra", "SCYLLA_USER": "monitor", "SCYLLA_PSSWD": "change-me"}
    with tempfile.TemporaryDirectory() as tmp:
        bad = example()
        bad["grafana"]["admin_password"] = 987654321
        assert "987654321" not in rejected(smc.load, write_config(tmp, bad))
        path = os.path.join(tmp, "broken.yaml")
        with open(path, "w") as f:
            f.write("version: 1\ngrafana:\n  admin_password: s3cret: [\n")
        message = rejected(smc.load, path)
        assert "s3cret" not in message and message.startswith("line 3")


def test_strict():
    with tempfile.TemporaryDirectory() as tmp:
        cfg = example()
        cfg["stack"]["unknown"] = 1
        cfg["targets"]["scylla"][0]["lables"] = {}
        cfg["grafana"]["env"]["GF_FREE_KEY"] = "1"
        path = write_config(tmp, cfg)
        smc.load(path)
        message = rejected(smc.load, path, True)
        assert "'unknown' was unexpected" in message and "'lables' was unexpected" in message
        assert "GF_FREE_KEY" not in message


def test_rules():
    cfg = example()
    cfg["stack"]["thanos_sidecar"] = True
    del cfg["storage"]["prometheus_dir"]
    assert "needs storage.prometheus_dir" in rejected(smc.normalize, cfg, DIRS)
    del cfg["targets"]["node_exporter"]
    with tempfile.TemporaryDirectory() as tmp:
        cfg["storage"]["prometheus_dir"] = "/p"
        smc.render(cfg, tmp)
        scylla = open(os.path.join(tmp, "targets/scylla_servers.yml")).read()
        assert open(os.path.join(tmp, "targets/node_exporter_servers.yml")).read() == scylla
        del cfg["targets"]["manager"]
        smc.render(cfg, tmp)
        assert yaml.safe_load(open(os.path.join(tmp, "targets/scylla_manager_servers.yml"))) == []


def test_manager_agent_targets():
    """targets.manager_agent replaces the copy of scylla; the rest stays as the golden files."""
    golden = tree(os.path.join(GOLDEN, "staging"))
    cfg = example()
    cfg["targets"]["manager_agent"] = [{"targets": ["10.0.0.1:26090", "10.0.0.2"], "labels": {"cluster": "cluster1"}}]
    with tempfile.TemporaryDirectory() as tmp:
        smc.render(cfg, tmp)
        rendered = tree(tmp)
    assert yaml.safe_load(rendered.pop("targets/scylla_manager_agents.yml")) == cfg["targets"]["manager_agent"]
    assert golden.pop("targets/scylla_manager_agents.yml") == golden["targets/scylla_servers.yml"]
    assert rendered == golden
    # the manager_agent job adds 5090 only to a target without a port
    job = [j for j in yaml.safe_load(open("prometheus/prometheus.yml.template"))["scrape_configs"]
           if j["job_name"] == "manager_agent"][0]
    port, address = job["relabel_configs"][:2]
    assert re.fullmatch(port["regex"], "10.0.0.1:26090") and not re.fullmatch(port["regex"], "10.0.0.2")
    assert address["replacement"] == "${1}:5090" and not re.fullmatch(address["regex"], "10.0.0.1:26090;::")


def test_start_all_values():
    """Values a writer sends as start-all.sh flags today reach start-all.sh unchanged."""
    cfg = example()
    cfg["stack"]["manager_version"] = "3.5"
    cfg["storage"] = {"prometheus_dir": "/data/prometheus", "alertmanager_dir": "/data/alertmanager",
                      "loki_dir": "/data/loki", "retention_days": 30}
    cfg["cluster"] = "#1234"
    with tempfile.TemporaryDirectory() as tmp:
        smc.load(write_config(tmp, cfg))
    argv, _ = smc.normalize(cfg, DIRS)
    assert values(argv, "-M") == ["3.5"]
    assert values(argv, "-d") == ["/data/prometheus"] and values(argv, "-f") == ["/data/alertmanager"]
    assert "-G" not in argv and values(argv, "-k") == ["/data/loki"]
    assert "--storage.tsdb.retention.time=30d" in values(argv, "-b")
    assert values(argv, "--cluster-label") == ["#1234"]
    # prometheus-config.sh renders the label quoted, and promtool accepts it
    with tempfile.TemporaryDirectory() as tmp:
        staging = render_and_check(tmp, argv)
        prom = yaml.safe_load(open(os.path.join(staging, "prometheus", "prometheus.yml")))
        assert prom["global"]["external_labels"]["cluster"] == "#1234"
        jobs = {j["job_name"]: j for j in prom["scrape_configs"]}
        for job in ("prometheus", "grafana"):
            assert jobs[job]["static_configs"][0]["labels"]["cluster"] == "#1234"


def test_loki_section():
    """loki: the data directory, the retention, and the rules, which the
    watcher writes in a directory of their own for --loki-rules-dir."""
    cfg = example()
    argv, _ = smc.normalize(cfg, DIRS)
    assert values(argv, "-k") == ["/data/loki"] and values(argv, "--loki-retention") == ["7d"]
    assert values(argv, "--loki-rules-dir") == ["/srv/monitoring/config-build/live/loki_rules"]
    with tempfile.TemporaryDirectory() as tmp:
        smc.render(cfg, tmp)
        path = os.path.join(tmp, "loki_rules", "rules.yml")
        assert yaml.safe_load(open(path)) == cfg["loki"]["alert_rules"]
        # no groups: an empty directory, which is no Loki alerts
        cfg["loki"]["alert_rules"] = {"groups": []}
        smc.render(cfg, tmp)
        assert not os.path.exists(path)
        assert "--loki-rules-dir" in smc.normalize(cfg, DIRS)[0]
        # no section: the shipped rules
        del cfg["loki"]["alert_rules"]
        assert "--loki-rules-dir" not in smc.normalize(cfg, DIRS)[0]
        # storage.loki_dir, the older place of the directory, has to agree
        cfg["storage"]["loki_dir"] = "/data/loki"
        assert values(smc.normalize(cfg, DIRS)[0], "-k") == ["/data/loki"]
        cfg["storage"]["loki_dir"] = "/other"
        assert rejected(smc.normalize, cfg, DIRS) == "loki.dir: storage.loki_dir names another directory"
        for bad in ({"retention": "7 days"}, {"retention": "1h2d"}, {"retention": ""}, {"alert_rules": {}}, {"alert_rules": {"groups": [{"name": "x"}]}},
                    {"alert_rules": {"groups": [{"name": "x", "rules": [{"alert": "a"}]}]}}):
            cfg = example()
            cfg["loki"] = bad
            assert rejected(smc.load, write_config(tmp, cfg)).startswith("loki."), bad


def stack_copy(tmp):
    """The files prometheus-config.sh needs, in a monitoring directory of its own."""
    os.makedirs(os.path.join(tmp, "prometheus"))
    for f in ["prometheus-config.sh", "versions.sh", "network-lib.sh"] + glob.glob("prometheus/*.template"):
        shutil.copy2(f, os.path.join(tmp, f))
    return tmp


def render_and_check(tmp, argv):
    """Renders prometheus.yml into a staging directory as prepare does, and
    checks it with promtool when the image is pulled. Returns the staging directory."""
    monitoring = stack_copy(os.path.join(tmp, "m"))
    # a space in the path checks that prometheus-config.sh quotes --output-dir
    staging = os.path.join(tmp, "staging dir")
    smc.render_prometheus_config(argv, staging, monitoring)
    assert not os.path.exists(os.path.join(monitoring, "prometheus", "build"))
    versions = smc.stack_versions(monitoring)
    if shutil.which("docker") and subprocess.run(["docker", "image", "inspect", "prom/prometheus:" + versions[0]],
                                                 capture_output=True).returncode == 0:
        smc.validate(staging, versions)
    else:
        print("skipped promtool: docker or prom/prometheus:%s is not available" % versions[0])
    return staging


def test_validate_prometheus_config():
    """prepare renders prometheus.yml into staging; promtool's error rejects the file."""
    argv, _ = smc.normalize(example(), DIRS)
    assert smc.prometheus_config_cmd(argv) == ["./prometheus-config.sh", "--cluster-label", "cluster1", "-D",
                                               "--restart=unless-stopped", "-A", "127.0.0.1", "--vector-search"]
    with tempfile.TemporaryDirectory() as tmp:
        staging = render_and_check(tmp, argv)
        calls = []

        def fake(cmd, **kwargs):
            calls.append(cmd)
            return SimpleNamespace(returncode=1, stdout="Checking /c/prometheus.yml\n  FAILED: parsing YAML file\n")
        assert rejected(smc.validate, staging, ("v1", "v2"), fake) == "prometheus config: FAILED: parsing YAML file"
        assert calls[0][-4:] == ["check", "config", "--syntax-only", "/c/prometheus.yml"]
        fail = lambda cmd, **kwargs: SimpleNamespace(returncode=1, stdout="illegal option: -x\n")
        assert rejected(smc.render_prometheus_config, argv, staging, tmp, fail) == \
            "prometheus config: prometheus-config.sh failed: illegal option: -x"
        # a last option without its value fails, and leaves prometheus/build alone
        monitoring = os.path.join(tmp, "m")
        res = subprocess.run(["./prometheus-config.sh", "-m", "aalert:9093", "--output-dir"], cwd=monitoring,
                             capture_output=True, text=True)
        assert res.returncode == 1 and "No value given to --output-dir" in res.stderr
        assert not os.path.exists(os.path.join(monitoring, "prometheus", "build"))


def test_no_manager():
    """No targets.manager, --no-manager and its older form manager_version none reach
    start-all.sh as --no-manager; Prometheus then scrapes neither the manager nor its
    agents, and no manager dashboards load."""
    assert "--no-manager" not in smc.normalize(example(), DIRS)[0]
    cfg = example()
    cfg["stack"]["manager_version"] = "none"
    for argv in (smc.normalize(cfg, DIRS)[0], with_extra("--no-manager")[0], with_extra("-M none")[0]):
        assert argv.count("--no-manager") == 1 and "none" not in argv, argv
        assert "--no-manager" in smc.prometheus_config_cmd(argv)
    cfg = example()
    del cfg["targets"]["manager"]
    argv, _ = smc.normalize(cfg, DIRS)
    assert argv.count("--no-manager") == 1
    # adding or removing targets.manager restarts the stack, its content does not
    assert smc.plan(example(), cfg) == {smc.RESTART} == smc.plan(cfg, example())
    changed = example()
    changed["targets"]["manager"] = [{"targets": ["10.9.9.9:5090"]}]
    assert smc.RESTART not in smc.plan(example(), changed)
    # no manager or agent target files reach the live target directory
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        assert apply(args, stack, host, example()) == 0
        live = os.path.join(tmp, "config-build/live/targets")
        assert "scylla_manager_servers.yml" in os.listdir(live)
        assert apply(args, stack, host, cfg) == 0
        assert sorted(os.listdir(live)) == ["node_exporter_servers.yml", "scylla_servers.yml", "vector_search_servers.yml"]
    with tempfile.TemporaryDirectory() as tmp:
        jobs = lambda staging: {j["job_name"] for j in yaml.safe_load(
            open(os.path.join(staging, "prometheus", "prometheus.yml")))["scrape_configs"]}
        assert {"manager_agent", "scylla_manager"} <= jobs(render_and_check(os.path.join(tmp, "with"), ["-M", "3.5"]))
        without = jobs(render_and_check(os.path.join(tmp, "without"), argv))
        assert not {"manager_agent", "scylla_manager"} & without and {"scylla", "node_exporter"} <= without
        # generate-dashboards.sh -t writes the dashboard loaders only
        with_manager, no_manager = ["load.2025.3.yaml", "load.manager_3.yaml"], ["load.2025.3.yaml"]
        for flags, loaders in ((["-M", "3.5"], with_manager), (["-M", "none"], no_manager),
                               (["-M", "3.5", "--no-manager"], no_manager), (["--no-manager", "-M", "3.5"], no_manager)):
            manager = "-".join(flags)
            out = os.path.join(tmp, "dashboards-" + manager)
            os.makedirs(out)
            subprocess.run(["./generate-dashboards.sh", "-t", "-v", "2025.3"] + flags + ["-B", out],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            assert sorted(os.listdir(out)) == loaders, (manager, os.listdir(out))


def test_validate():
    calls = []

    def fake(cmd, **kwargs):
        calls.append(cmd)
        failed = "promtool" in cmd
        return SimpleNamespace(returncode=1 if failed else 0,
                               stdout="Checking /c/prometheus.rules.yml\n  FAILED:\nbad expression\n" if failed else "")

    with tempfile.TemporaryDirectory() as tmp:
        smc.render(example(), tmp)
        assert rejected(smc.validate, tmp, ("v1", "v2"), fake) == "alert_rules: FAILED: bad expression"
        assert "prom/prometheus:v1" in calls[0]
        calls.clear()
        os.remove(os.path.join(tmp, "rules/prometheus.rules.yml"))
        os.rmdir(os.path.join(tmp, "rules"))
        smc.validate(tmp, ("v1", "v2"), fake)
        assert len(calls) == 1 and "prom/alertmanager:v2" in calls[0]


def test_check_status():
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["cp", "versions.sh", tmp], check=True)
        ok = lambda cmd, **kwargs: SimpleNamespace(returncode=0, stdout="")
        args = SimpleNamespace(config_file=[EXAMPLE], monitoring_dir=tmp, staging_dir=None, strict=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            assert smc.check(args, ok) == 0
        assert out.getvalue().startswith("./start-all.sh -v 2025.3 ")
        # check leaves the running watcher's status and staging alone
        assert not os.path.exists(os.path.join(tmp, "config-state"))
        assert not os.path.exists(os.path.join(tmp, "config-build"))
        bad = example()
        bad["stack"]["log_collector"] = "loki"
        args.config_file = [write_config(tmp, bad)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            assert smc.check(args, ok) == 1
        assert out.getvalue().startswith("rejected: stack.log_collector: must be one of")
        # a rules directory of the user's own has to exist before anything stops
        cfg = example()
        del cfg["loki"]["alert_rules"]
        # only the watcher's own directory may be missing; without Loki the directory is not used
        for flags, code in (("--loki-rules-dir /no/such/dir", 1), ("--loki-rules-dir " + tmp, 0),
                            ("--loki-rules-dir %s/config-build/live/loki-rulse" % tmp, 1),
                            ("--loki-rules-dir /no/such/dir --no-log-collector", 0)):
            cfg["stack"]["extra_flags"] = [flags]
            args.config_file = [write_config(tmp, cfg)]
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                assert smc.check(args, ok) == code
        cfg["stack"]["extra_flags"] = ["--loki-rules-dir /no/such/dir"]
        args.config_file = [write_config(tmp, cfg)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            assert smc.check(args, ok) == 1
        assert out.getvalue().startswith("rejected: --loki-rules-dir: the directory does not exist")
        # secrets are masked in the printed command line
        cfg = example()
        cfg["grafana"]["env"]["GF_AUTH_CLIENT_SECRET"] = "s3cret"
        cfg["stack"]["extra_flags"] = ["--grafana-render-token tok3n"]
        args.config_file = [write_config(tmp, cfg)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            assert smc.check(args, ok) == 0
        assert "s3cret" not in out.getvalue() and "tok3n" not in out.getvalue()
        assert "GF_AUTH_CLIENT_SECRET=***" in out.getvalue()


def test_strict_tls():
    """--strict keeps the tls if/then: enabled TLS still needs every field."""
    for field in ("ca_crt", "server_crt", "server_key", "listen_ip"):
        cfg = example()
        cfg["tls"].pop(field)
        with tempfile.TemporaryDirectory() as tmp:
            try:
                smc.load(write_config(tmp, cfg), strict=True)
            except smc.ConfigError as e:
                assert field in e.args[0], e.args[0]
                continue
        raise AssertionError(field)


def test_unknown_option_value_hidden():
    try:
        smc.parse_flags(["--grafana-render-token=s3cret"])
        raise AssertionError("accepted")
    except smc.ConfigError as e:
        assert "s3cret" not in e.args[0] and "--grafana-render-token" in e.args[0]
    assert smc.masked(["-D", "--env=SCYLLA_PASSWORD=s3cret -e FOO=1"]) == ["-D", "--env=SCYLLA_PASSWORD=*** -e FOO=1"]


def test_stack_components():
    """A secondary stack: the ports versions.sh assigns it, and no Loki."""
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        argv = ["--stack", "2", "-p", "9999", "--log-collector", "alloy"]
        assert stack.components(argv) == [("prometheus", "9052", "/-/ready"), ("grafana", "3002", "/api/health"),
                                          ("alertmanager", "9042", "/-/ready")]
        assert ("loki", "3100", "/ready") in stack.components(["--log-collector", "alloy"])


def test_bad_values_rejected():
    for flags in (['-c "x'], ['-b ""'], ['--param "grafana, "']):
        cfg = example()
        cfg["stack"]["extra_flags"] = flags
        try:
            smc.normalize(cfg, smc.Dirs("/m"))
        except smc.ConfigError:
            continue
        raise AssertionError(flags)
    cfg = example()
    cfg["stack"]["docker_args"] = ['"x']
    try:
        smc.normalize(cfg, smc.Dirs("/m"))
        raise AssertionError("docker_args")
    except smc.ConfigError:
        pass


def test_plan():
    old = example()

    def actions(change):
        new = copy.deepcopy(old)
        change(new)
        return smc.plan(old, new)

    assert smc.plan(None, old) == smc.FIRST_APPLY
    assert actions(lambda c: c["targets"]["scylla"][0]["targets"].append("10.0.0.9")) == set()
    assert actions(lambda c: c["targets"]["vector_search"][0]["targets"].append("10.0.0.9")) == set()
    assert actions(lambda c: c["targets"].update(manager_agent=[{"targets": ["10.0.0.1:26090"]}])) == set()
    assert actions(lambda c: c["targets"].pop("vector_search")) == {"restart_stack"}
    assert actions(lambda c: c["alert_rules"]["groups"].append({"name": "x", "rules": []})) == {"reload_prometheus"}
    assert actions(lambda c: c.pop("alert_rules")) == {"restart_stack"}
    assert actions(lambda c: c["alertmanager_config"].update(receivers=[])) == {"reload_alertmanager"}
    # Loki reads the cluster label of its alerts when it starts
    assert actions(lambda c: c.update(cluster="c2")) == {"restart_stack"}
    # Loki reads its rules again by itself; the directory comes and goes with a restart
    assert actions(lambda c: c["loki"]["alert_rules"]["groups"].clear()) == set()
    assert actions(lambda c: c["loki"].pop("alert_rules")) == {"restart_stack"}
    assert actions(lambda c: c["loki"].update(retention="2w")) == {"restart_stack"}
    assert actions(lambda c: c["grafana"].update(admin_password="x")) == {"grafana_password"}
    assert actions(lambda c: c["grafana"]["datasource"].update(scylla_password="x")) == {"grafana_datasource"}
    assert actions(lambda c: c["grafana"].update(default_theme="dark")) == {"restart_stack"}
    assert actions(lambda c: c["storage"].update(retention_days=60)) == {"restart_stack"}
    assert actions(lambda c: c["stack"].update(scylla_version="2025.4")) == {"restart_stack"}
    assert actions(lambda c: c["tls"].update(server_key="k")) == {"install_certs", "reload_traefik"}
    assert actions(lambda c: c["tls"].update(listen_ip="10.0.0.11")) == {"start_traefik"}
    assert actions(lambda c: c["systemd"].clear()) == {"systemd_dropins"}
    assert actions(lambda c: c["tls"].update(thanos_port=10903)) == {"reload_traefik"}
    # start-all.sh reads it on the next restart
    assert actions(lambda c: c["stack"].update(quick_startup=True)) == set()
    # to false, Grafana deletes the data source; to true, start-all.sh writes it
    assert actions(lambda c: c["grafana"].update(thanos_datasource=False)) == {"thanos_datasource"}
    old["grafana"]["thanos_datasource"] = False
    assert actions(lambda c: c["grafana"].update(thanos_datasource=True)) == {"restart_stack"}
    assert actions(lambda c: c["grafana"].pop("thanos_datasource")) == {"restart_stack"}
    old["grafana"]["thanos_datasource"] = True
    # true is the default: adding or removing it changes nothing
    assert actions(lambda c: c["grafana"].pop("thanos_datasource")) == set()
    old["grafana"].pop("thanos_datasource")
    assert actions(lambda c: c["grafana"].update(thanos_datasource=True)) == set()
    old["grafana"]["thanos_datasource"] = True
    assert actions(lambda c: c.update(docker={"http_proxy": "http://10.0.0.5:3128"})) == \
        {"docker_proxy", "restart_stack"}
    # a restart covers the reloads, not the password or the certificates
    assert actions(lambda c: (c["storage"].update(retention_days=60), c.update(cluster="c2"),
                              c["grafana"].update(admin_password="x"), c["tls"].update(server_key="k"))) == \
        {"restart_stack", "grafana_password", "install_certs"}


class FakeHost:
    """Records commands, answers the versions and Grafana name lookups, and
    fails the commands named in fail."""

    def __init__(self, fail=()):
        self.commands = []
        self.envs = []
        self.fail = set(fail)

    def run(self, cmd, **kwargs):
        if cmd[0] == "bash" and "STACK_PROMETHEUS" in cmd[2]:
            return SimpleNamespace(returncode=0, stdout="9052 3002 9042\n")
        if cmd[0] == "bash" and "versions.sh" in cmd[2]:
            return SimpleNamespace(returncode=0, stdout="v1 v2\n")
        if cmd[0] == "bash":
            return SimpleNamespace(returncode=0, stdout="agraf\n")
        if cmd[0] == "docker" and cmd[1] == "run":
            return SimpleNamespace(returncode=0, stdout="")
        if cmd[0] == "./prometheus-config.sh" and "--output-dir" in cmd:
            # the render validate checks; test_validate_prometheus_config covers it
            return SimpleNamespace(returncode=0, stdout="")
        self.commands.append((cmd, kwargs.get("input")))
        self.envs.append(kwargs.get("env") or {})
        return SimpleNamespace(returncode=1 if os.path.basename(cmd[0]) in self.fail else 0, stdout="")


def make_stack(tmp, host):
    for f in ("versions.sh", "network-lib.sh"):
        subprocess.run(["cp", f, tmp], check=True)
    os.makedirs(os.path.join(tmp, "grafana"))
    for f in ("datasource.scylla.yml", "datasource.psswd.scylla.yml"):
        subprocess.run(["cp", os.path.join("grafana", f), os.path.join(tmp, "grafana")], check=True)
    args = SimpleNamespace(monitoring_dir=tmp, staging_dir=None, strict=False, auto_revert=False, force=False,
                           cert_dir="/certs", root_helper="/helper", health_timeout=0, config_file=[], state_dir=None)
    dirs = smc.make_dirs(args)
    http = lambda method, url: 200
    return args, smc.Stack(dirs, args, host.run, http, sleep=lambda s: None, listening=lambda h, port: True)


def apply(args, stack, host, cfg):
    args.config_file = [write_config(args.monitoring_dir, cfg)]
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        return smc.apply_once(args, stack, host.run)


def names(host):
    """Each command: its program, and the root helper's subcommand."""
    out = []
    for cmd, _ in host.commands:
        if cmd[0] == "sudo":
            out.append("helper " + cmd[3])
        else:
            out.append(" ".join([os.path.basename(cmd[0])] + [w for w in cmd[1:2] if w.startswith("-") or cmd[0] == "docker"]))
    return out


def traefik_beside(seq):
    """names() with start-traefik.sh, which runs beside start-all.sh, right
    after kill-all.sh, whichever of the two the thread ran first."""
    seq = list(seq)
    if "kill-all.sh --traefik" in seq and "start-traefik.sh" in seq:
        assert seq.index("kill-all.sh --traefik") < seq.index("start-traefik.sh"), seq
    if "start-traefik.sh" in seq and "start-all.sh -v" in seq:
        seq.remove("start-traefik.sh")
        seq.insert(seq.index("start-all.sh -v"), "start-traefik.sh")
    return seq


def test_apply():
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        cfg = example()
        assert apply(args, stack, host, cfg) == 0
        assert traefik_beside(names(host)) == ["helper dropin", "helper certs", "kill-all.sh --traefik",
                                               "start-traefik.sh", "start-all.sh -v", "start-traefik.sh --check",
                                               "docker exec"]
        assert host.commands[0][0][-2:] == ["node-exporter.service",
                                            tmp + "/config-build/staging/systemd/node-exporter.service.conf"]
        assert host.commands[-1][1] == cfg["grafana"]["admin_password"]
        assert os.path.exists(os.path.join(tmp, "config-build/live/targets/scylla_servers.yml"))
        # the same file again does nothing
        host.commands.clear()
        assert apply(args, stack, host, cfg) == 0 and host.commands == []
        # a certificate rotation installs them and reloads traefik
        cfg["generation"] = "g2"
        cfg["tls"]["server_key"] = "-----BEGIN PRIVATE KEY-----\nnew\n-----END PRIVATE KEY-----\n"
        assert apply(args, stack, host, cfg) == 0
        assert names(host) == ["helper certs", "start-traefik.sh --reload"]
        # removing vector search restarts the stack and removes its target file
        host.commands.clear()
        cfg["generation"] = "g3"
        cfg["targets"].pop("vector_search")
        assert apply(args, stack, host, cfg) == 0
        assert not os.path.exists(os.path.join(tmp, "config-build/live/targets/vector_search_servers.yml"))
        assert traefik_beside(names(host)) == ["kill-all.sh --traefik", "start-traefik.sh", "start-all.sh -v",
                                               "start-traefik.sh --check"]


def test_apply_traefik_kept_without_tls():
    """kill-all.sh removes traefik only when this configuration runs it, or ran it before."""
    kills = lambda host: [n for n in names(host) if n.startswith("kill-all.sh")]
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        cfg = example()
        cfg["tls"]["enabled"] = False
        assert apply(args, stack, host, cfg) == 0
        assert kills(host) == ["kill-all.sh"]
        # TLS turned off with a restart: the traefik it ran goes too
        cfg["tls"]["enabled"] = True
        assert apply(args, stack, host, cfg) == 0
        host.commands.clear()
        cfg["tls"]["enabled"] = False
        cfg["storage"]["retention_days"] = 60
        assert apply(args, stack, host, cfg) == 0
        assert kills(host) == ["kill-all.sh --traefik"]
        # TLS off before and after: traefik stays
        host.commands.clear()
        cfg["storage"]["retention_days"] = 90
        assert apply(args, stack, host, cfg) == 0
        assert kills(host) == ["kill-all.sh"]
        # turning TLS off fails before the restart; the retry still removes traefik
        cfg["tls"]["enabled"] = True
        assert apply(args, stack, host, cfg) == 0
        host.commands.clear()
        host.fail = {"sudo"}
        cfg["tls"]["enabled"] = False
        cfg["storage"]["retention_days"] = 60
        cfg["systemd"].clear()
        assert apply(args, stack, host, cfg) == 1
        assert kills(host) == []
        host.fail = set()
        assert apply(args, stack, host, cfg) == 0
        assert kills(host) == ["kill-all.sh --traefik"]
        # once applied, the next restart leaves traefik
        host.commands.clear()
        cfg["storage"]["retention_days"] = 90
        assert apply(args, stack, host, cfg) == 0
        assert kills(host) == ["kill-all.sh"]


def test_apply_failure():
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        good = example()
        assert apply(args, stack, host, good) == 0
        bad = copy.deepcopy(good)
        bad["generation"] = "bad"
        bad["storage"]["retention_days"] = 60
        host.fail = {"start-all.sh"}
        assert apply(args, stack, host, bad) == 1
        status = json.load(open(os.path.join(tmp, "config-state/status.json")))
        assert status["state"] == "failed" and status["error"] == "start-all.sh failed"
        # the stack stays on the failed configuration, so a fix is planned from it
        host.fail = set()
        host.commands.clear()
        fixed = copy.deepcopy(good)
        fixed["generation"] = "fixed"
        assert apply(args, stack, host, fixed) == 0
        assert "start-all.sh" in [c.split()[0] for c in names(host)]
        # with --auto-revert the previous configuration comes back
        args.auto_revert = True
        host.fail = {"start-all.sh"}
        calls = []
        real_restart = stack.restart_stack

        def restart(argv, env, cfg, first=False, traefik=False, was_compose=None, old_argv=None):
            calls.append([v for v in smc.option_values(argv, "-b") if "retention" in v][0])
            if len(calls) == 1:
                real_restart(argv, env, cfg, first, traefik)
            host.fail = set()
        stack.restart_stack = restart
        assert apply(args, stack, host, bad) == 1
        status = json.load(open(os.path.join(tmp, "config-state/status.json")))
        assert status["state"] == "reverted" and status["applied_generation"] == "fixed"
        assert calls == ["--storage.tsdb.retention.time=60d", "--storage.tsdb.retention.time=30d"]


def test_apply_incomplete():
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        good = example()
        assert apply(args, stack, host, good) == 0
        # the drop-in fails before the restart the new version needs
        bad = copy.deepcopy(good)
        bad["generation"] = "g2"
        bad["stack"]["scylla_version"] = "2025.4"
        bad["systemd"]["missing.service"] = "[Service]\n"
        host.fail = {"sudo"}
        assert apply(args, stack, host, bad) == 1
        assert os.path.exists(os.path.join(tmp, "config-state/applied.incomplete"))
        # the fix runs every action, so the version change is not lost, and
        # removes the drop-in of the unit it dropped
        host.fail = set()
        host.commands.clear()
        fixed = copy.deepcopy(bad)
        fixed["generation"] = "g3"
        fixed["systemd"].pop("missing.service")
        assert apply(args, stack, host, fixed) == 0
        assert "start-all.sh -v" in names(host)
        assert [c[3:5] for c, _ in host.commands if c[0] == "sudo" and c[3] == "dropin"] == \
            [["dropin", "missing.service"], ["dropin", "node-exporter.service"]]
        assert not os.path.exists(os.path.join(tmp, "config-state/applied.incomplete"))


def test_force_removes_dropins():
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        cfg = example()
        assert apply(args, stack, host, cfg) == 0
        host.commands.clear()
        cfg["generation"] = "g2"
        cfg["systemd"].clear()
        args.force = True
        assert apply(args, stack, host, cfg) == 0
        assert ["dropin", "node-exporter.service", "--remove"] == host.commands[0][0][3:]



def test_compose_checked_before_apply():
    """In compose mode, make_compose.py builds the stack while the file is prepared:
    its error rejects the file before anything runs, and prometheus.yml is
    rendered with its prometheus-config.sh command."""
    import make_compose
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        stack.default_compose = True
        renders = []
        recorded = host.run

        def run(cmd, **kwargs):
            if cmd[0] == "./prometheus-config.sh" and "--output-dir" in cmd:
                renders.append((cmd, kwargs.get("env")))
            return recorded(cmd, **kwargs)
        host.run = run
        command = ["./prometheus-config.sh", "-m", "aalert:9093", "-G", "agraf:3000"]

        def build(argv, environ, cwd):
            if "-l" in argv:
                raise smc.ConfigError("Port mapping is not supported with host network")
            result = make_compose.Stack()
            result.commands = [command]
            return result
        stack.compose_build = build
        cfg = example()
        cfg["stack"]["extra_flags"] = ["-l", "-m 9094"]
        assert apply(args, stack, host, cfg) == 1
        status = json.load(open(os.path.join(tmp, "config-state/status.json")))
        assert status["state"] == "rejected" and status["error"].startswith("make_compose.py: Port mapping")
        assert host.commands == [] and not os.path.exists(os.path.join(tmp, "config-state/applied.yaml"))
        cfg["stack"]["extra_flags"] = []
        renders.clear()
        smc.prepare(args, smc.make_dirs(args), write_config(tmp, cfg), host.run, stack)
        cmd, env = renders[0]
        assert cmd[:-2] == command and cmd[-2] == "--output-dir" and env["PRIVATE_IP"] == cfg["tls"]["listen_ip"]


def test_tls_needs_loopback():
    """Without compose, TLS with services published outside loopback, or on
    the host network, is rejected before anything stops or starts."""
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        for bind, flags, error in ((None, [], "tls.enabled needs stack.bind_address"),
                                   ("0.0.0.0", [], "tls.enabled needs stack.bind_address"),
                                   ("127.0.0.1", ["-l"], "tls.enabled cannot be used with host network"),
                                   ("127.0.0.1", ["-D", "--net=host"], "tls.enabled cannot be used with host network"),
                                   ("127.0.0.1", ["--network name=host"], "tls.enabled cannot be used with host network"),
                                   ("127.0.0.1", ["--network  host"], "tls.enabled cannot be used with host network")):
            cfg = example()
            cfg["stack"].pop("bind_address", None)
            if bind:
                cfg["stack"]["bind_address"] = bind
            # a flag of start-all.sh, or else docker's, from stack.docker_args
            if not flags or flags[0] in ("-l", "-D"):
                cfg["stack"]["extra_flags"] = flags
            else:
                cfg["stack"]["docker_args"] = flags
            assert apply(args, stack, host, cfg) == 1, (bind, flags)
            status = json.load(open(os.path.join(tmp, "config-state/status.json")))
            assert status["state"] == "rejected" and status["error"].startswith(error), (bind, flags, status)
            assert host.commands == [], (bind, flags, host.commands)
        # without TLS the same file applies
        cfg["tls"]["enabled"] = False
        assert apply(args, stack, host, cfg) == 0


def test_apply_compose():
    import make_compose
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        stack.default_compose = True
        builds = []

        def build(argv, environ, cwd):
            builds.append((argv, environ))
            result = make_compose.Stack()
            result.compose = {"services": {}}
            result.env = {"GRAFANA_ADMIN_PASSWORD": environ["GRAFANA_ADMIN_PASSWORD"]}
            result.commands = [["./prometheus-config.sh", "-m", "aalert:9093"], ["./grafana-datasource.sh"]]
            return result
        stack.compose_build = build
        cfg = example()
        # the first apply removes what start-all.sh left, then compose brings the stack up
        assert apply(args, stack, host, cfg) == 0
        assert names(host) == ["helper dropin", "helper certs", "kill-all.sh --traefik", "prometheus-config.sh -m",
                               "grafana-datasource.sh", "docker compose", "docker exec"]
        argv, environ = builds[-1]
        assert "--traefik" in argv and environ["PRIVATE_IP"] == cfg["tls"]["listen_ip"]
        assert environ["CERT_DIR"] == "/certs" and environ["TRAEFIK_GENERATION"] == cfg["generation"]
        assert environ["THANOS_PORT"] == "10911"
        assert os.stat(os.path.join(tmp, ".env")).st_mode & 0o777 == 0o600
        assert os.path.exists(os.path.join(tmp, "docker-compose.yml"))
        # the cluster label: compose up, which recreates Prometheus and Loki for their new configs
        host.commands.clear()
        cfg["generation"] = "g2"
        cfg["cluster"] = "cluster2"
        assert apply(args, stack, host, cfg) == 0
        assert names(host) == ["prometheus-config.sh -m", "grafana-datasource.sh", "docker compose"]
        # a restart is compose up alone, which recreates only what changed
        host.commands.clear()
        cfg["generation"] = "g3"
        cfg["storage"]["retention_days"] = 60
        assert apply(args, stack, host, cfg) == 0
        assert names(host) == ["prometheus-config.sh -m", "grafana-datasource.sh", "docker compose"]
        # TLS off: compose up without traefik, which --remove-orphans removes
        host.commands.clear()
        cfg["generation"] = "g4"
        cfg["tls"]["enabled"] = False
        assert apply(args, stack, host, cfg) == 0
        assert names(host) == ["prometheus-config.sh -m", "grafana-datasource.sh", "docker compose"]
        assert "--traefik" not in builds[-1][0]


def test_switch_compose():
    """stack.compose takes precedence over WATCHER_COMPOSE in env.sh; a change
    of it removes the stack of the old mode and starts the new one."""
    import make_compose
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        with open(os.path.join(tmp, "env.sh"), "w") as f:
            f.write("WATCHER_COMPOSE=1\n")

        def build(argv, environ, cwd):
            result = make_compose.Stack()
            result.compose = {"services": {}}
            result.commands = [["./prometheus-config.sh", "-m", "aalert:9093"]]
            return result
        stack.compose_build = build
        cfg = example()
        cfg["tls"]["enabled"] = False
        assert apply(args, stack, host, cfg) == 0
        assert "docker compose" in names(host) and "start-all.sh -v" not in names(host)
        # to one container at a time: compose down, then kill-all.sh and start-all.sh
        host.commands.clear()
        cfg["generation"] = "g2"
        cfg["stack"]["compose"] = False
        assert apply(args, stack, host, cfg) == 0
        assert names(host)[:3] == ["docker compose", "kill-all.sh", "start-all.sh -v"]
        assert host.commands[0][0] == ["docker", "compose", "down", "--remove-orphans"]
        # the field removed, with a default that is the mode already running: no restart
        host.commands.clear()
        cfg["generation"] = "g2b"
        del cfg["stack"]["compose"]
        with open(os.path.join(tmp, "env.sh"), "w") as f:
            f.write("")
        stack.default_compose = None
        assert apply(args, stack, host, cfg) == 0
        assert "start-all.sh -v" not in names(host) and "kill-all.sh" not in names(host)
        # back to compose: kill-all.sh removes what start-all.sh ran
        host.commands.clear()
        cfg["generation"] = "g3"
        cfg["stack"]["compose"] = True
        assert apply(args, stack, host, cfg) == 0
        assert names(host) == ["kill-all.sh", "prometheus-config.sh -m", "docker compose"]
        assert host.commands[-1][0][2:4] == ["up", "-d"]
        # a named stack's own compose files; none written, nothing to take down
        host.commands.clear()
        stack.compose_down(["--stack", "2"])
        assert host.commands == []
        open(os.path.join(tmp, "docker-compose.stack2.yml"), "w").close()
        stack.compose_down(["--stack", "2"])
        assert host.commands[0][0] == ["docker", "compose", "-f", "docker-compose.stack2.yml",
                                       "--env-file", ".env.stack2", "down", "--remove-orphans"]


def test_full_apply_when_down():
    """A container that went down, whose port refuses connections, is started
    by a stack restart, also when the file's changes start nothing, in
    start-all.sh and in compose mode; the privileged actions that did not
    change do not run again. A component that takes connections is up,
    however slow; ports that cannot be worked out are not a component down;
    a forced apply and a rejected file are not checked."""
    import make_compose
    for compose in (False, True):
        with tempfile.TemporaryDirectory() as tmp:
            host = FakeHost()
            args, stack = make_stack(tmp, host)
            args.auto_revert = True
            if compose:
                stack.default_compose = True

                def build(argv, environ, cwd):
                    result = make_compose.Stack()
                    result.compose = {"services": {}}
                    result.commands = [["./prometheus-config.sh", "-m", "aalert:9093"]]
                    return result
                stack.compose_build = build
            cfg = example()
            assert apply(args, stack, host, cfg) == 0
            restart = "docker compose" if compose else "start-all.sh -v"
            ports = []

            # Grafana crashed: its port refuses connections, and it is not
            # ready, until the stack restarts
            def listening(h, port):
                ports.append((h, port))
                return port != "3000" or restart in names(host)

            def health(argv, c, timeout=None):
                if restart not in names(host):
                    raise smc.ApplyError("grafana: not ready")
            stack.listening, stack.health = listening, health
            host.commands.clear()
            cfg["generation"] = "g2"
            assert apply(args, stack, host, cfg) == 0
            status = json.load(open(os.path.join(tmp, "config-state/status.json")))
            assert status["state"] == "applied" and status["generation"] == "g2"
            assert yaml.safe_load(open(os.path.join(tmp, "config-state/applied.yaml")))["generation"] == "g2"
            assert ("127.0.0.1", "3000") in ports and restart in names(host)
            # compose up starts the exited container; drop-ins, certificates
            # and the password are left as they are
            assert not [n for n in names(host) if n.startswith("helper") or n == "docker exec"]
            assert ("kill-all.sh --traefik" in names(host)) != compose
            # every port takes connections: the same change starts nothing
            stack.listening = lambda h, port: ports.append(port) or True
            stack.health = lambda argv, c, timeout=None: None
            ports.clear()
            host.commands.clear()
            cfg["generation"] = "g3"
            assert apply(args, stack, host, cfg) == 0
            # Alloy, the renderer, the Thanos sidecar and, with TLS, traefik's ping port too
            assert set(ports) == {"9090", "3000", "9093", "3100", "12345", "8081", "10911", "8080"}
            assert restart not in names(host)
            # Promtail, on its port, when it is the collector
            cfg["stack"]["log_collector"] = "promtail"
            cfg["generation"] = "g3a"
            assert apply(args, stack, host, cfg) == 0
            ports.clear()
            cfg["generation"] = "g3a2"
            assert apply(args, stack, host, cfg) == 0 and "9080" in ports and "12345" not in ports

            def probed(env):
                """The ports the check probes with env as env.sh."""
                smc.write_file(os.path.join(tmp, "env.sh"), env)
                seen, listening = [], stack.listening
                stack.listening = lambda h, port: seen.append(port) or True
                assert smc.container_down(smc.make_dirs(args), stack) is False
                stack.listening = listening
                os.remove(os.path.join(tmp, "env.sh"))
                return seen
            # start-loki.sh takes PROMTAIL_PORT, compose does not; both take LOKI_PORT_CMD
            assert ("19080" in probed("PROMTAIL_PORT=19080\n")) != compose
            assert "19081" in probed('LOKI_PORT_CMD="-t 19081"\n')
            # start-loki.sh runs no Promtail with NO_PROMTAIL=1, compose does
            assert ("9080" in probed("NO_PROMTAIL=1\n")) == compose
            assert "8081" in probed("")
            # under host networking Promtail listens on 9080, whatever its port
            applied = os.path.join(tmp, "config-state/applied.yaml")
            text = open(applied).read()
            host_net = yaml.safe_load(text)
            host_net["stack"]["docker_args"].append("--net=host")
            smc.write_file(applied, yaml.safe_dump(host_net), 0o600)
            seen = probed('LOKI_PORT_CMD="-t 19081"\n')
            assert "9080" in seen and "19081" not in seen
            # no renderer with --no-renderer
            host_net["stack"]["extra_flags"].append("--no-renderer")
            smc.write_file(applied, yaml.safe_dump(host_net), 0o600)
            assert "8081" not in probed("")
            smc.write_file(applied, text, 0o600)
            # Thanos that env.sh starts
            assert "10903" in probed("RUN_LOCAL_THANOS=1\n")
            # the collector's port from env.sh, as start-all.sh takes it
            cfg["stack"]["log_collector"] = "alloy"
            cfg["generation"] = "g3e"
            assert apply(args, stack, host, cfg) == 0
            # and the sidecar's, which compose publishes on 10911 anyway
            smc.write_file(os.path.join(tmp, "env.sh"), "ALLOY_PORT=12346\nTHANOS_SC_PORT=10921\n")
            ports.clear()
            cfg["generation"] = "g3e2"
            assert apply(args, stack, host, cfg) == 0 and "12346" in ports and "12345" not in ports
            assert ("10911" in ports, "10921" in ports) == (compose, not compose)
            # an override that is not a port: a warning, and nothing is known to be down
            smc.write_file(os.path.join(tmp, "env.sh"), "ALLOY_PORT=abc\n")
            assert quiet(smc.container_down, smc.make_dirs(args), stack) == (
                False, "warning: cannot check the stack's ports: ValueError\n")
            smc.write_file(os.path.join(tmp, "env.sh"), "ALLOY_PORT=70000\n")
            assert quiet(smc.container_down, smc.make_dirs(args), stack) == (
                False, "warning: cannot check the stack's ports: ValueError\n")
            # -h in env.sh, on which make_compose.py exits
            smc.write_file(os.path.join(tmp, "env.sh"), 'LOKI_PORT_CMD="-h"\n')
            down, out = quiet(smc.container_down, smc.make_dirs(args), stack)
            assert down is False and out.endswith("warning: cannot check the stack's ports: SystemExit\n")
            os.remove(os.path.join(tmp, "env.sh"))
            # the Thanos query, when the stack runs it
            cfg["stack"]["local_thanos"] = True
            cfg["generation"] = "g3b"
            assert apply(args, stack, host, cfg) == 0
            stack.listening = lambda h, port: port != "10903"
            host.commands.clear()
            cfg["generation"] = "g3c"
            assert apply(args, stack, host, cfg) == 0 and restart in names(host)
            # ports that cannot be worked out: nothing is known to be down
            stack.listening = lambda h, port: False
            components = stack.components

            def no_ports(argv):
                raise smc.ApplyError("--stack 2: versions.sh assigns it no ports")
            stack.components = no_ports
            host.commands.clear()
            cfg["generation"] = "g3d"
            assert apply(args, stack, host, cfg) == 0 and restart not in names(host)
            stack.components = components
            # nor is a malformed applied.yaml
            applied = os.path.join(tmp, "config-state/applied.yaml")
            text = open(applied).read()
            smc.write_file(applied, "stack: 1\n", 0o600)
            # the warning names the error, not the file's values
            assert quiet(smc.container_down, smc.make_dirs(args), stack) == (
                False, "warning: cannot check the stack's ports: AttributeError\n")
            smc.write_file(applied, text, 0o600)
            # a forced apply runs everything anyway, and a rejected file runs nothing
            stack.listening = lambda h, port: ports.append(port) or True
            ports.clear()
            args.force = True
            cfg["generation"] = "g4"
            assert apply(args, stack, host, cfg) == 0 and ports == []
            args.force = False
            cfg["generation"] = "g5"
            cfg["tls"]["listen_ip"] = ""
            assert apply(args, stack, host, cfg) == 1 and ports == []
            assert json.load(open(os.path.join(tmp, "config-state/status.json")))["state"] == "rejected"


def test_port_listening():
    """Only a refused connection is a port nobody listens on."""
    import socket
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    port = server.getsockname()[1]
    assert smc.port_listening("127.0.0.1", port)
    server.close()
    assert not smc.port_listening("127.0.0.1", port)


def test_stack_flags():
    """stack.quick_startup and grafana.thanos_datasource are start-all.sh
    flags; their defaults add none."""
    cfg = example()
    argv, _ = smc.normalize(cfg, DIRS)
    assert "--quick-startup" not in argv and "--no-thanos-datasource" not in argv
    cfg["stack"]["quick_startup"] = True
    cfg["grafana"]["thanos_datasource"] = False
    with tempfile.TemporaryDirectory() as tmp:
        smc.load(write_config(tmp, cfg))
    argv, _ = smc.normalize(cfg, DIRS)
    assert "--quick-startup" in argv and "--no-thanos-datasource" in argv


def test_docker_proxy():
    """docker's proxy environment file: one quoted line per proxy, 0600 since
    a URL can hold credentials, and no value that could add a line or another
    variable."""
    cfg = example()
    cfg["docker"] = {"http_proxy": "http://10.0.0.5:3128", "https_proxy": "http://u:p%40$s@10.0.0.5:3128"}
    with tempfile.TemporaryDirectory() as tmp:
        smc.load(write_config(tmp, cfg))
        smc.render(cfg, tmp)
        path = os.path.join(tmp, "docker/proxy.env")
        assert open(path).read() == 'HTTP_PROXY="http://10.0.0.5:3128"\nHTTPS_PROXY="http://u:p%40$s@10.0.0.5:3128"\n'
        assert os.stat(path).st_mode & 0o777 == 0o600
        cfg["docker"] = {}
        smc.render(cfg, tmp)
        assert not os.path.exists(os.path.join(tmp, "docker"))
        for bad in ('http://a" "LD_PRELOAD=/x', "http://a\nExecStartPre=/x", "10.0.0.5:3128", "http://a\\b",
                    "http:///x", "http://?q", "http://#f", "http://user@", "http://:3128", "http://a:3128\n",
                    "http://a\x01b:3128", "http://a\x7f:3128"):
            cfg["docker"] = {"http_proxy": bad}
            assert rejected(smc.load, write_config(tmp, cfg)).startswith("docker.http_proxy: must match")
        # a section without a proxy, a misspelled one, is rejected, not
        # taken as the proxy removed
        for bad in ({}, {"htp_proxy": "http://10.0.0.5:3128"}):
            cfg["docker"] = bad
            assert rejected(smc.load, write_config(tmp, cfg)).startswith("docker")
        cfg["docker"] = {"https_proxy": "http://10.0.0.5:3128"}
        smc.load(write_config(tmp, cfg))


def test_removed_login():
    """start-all.sh keeps the ScyllaDB datasource file when it gets no login:
    a stack restart without one removes the file with the old login, and
    keeps a file of configure_scylla_datasource.py."""
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        cfg = example()
        path = os.path.join(tmp, "grafana/provisioning/datasources/datasource.scylla.yml")
        smc.write_file(path, "password: old\n")
        assert apply(args, stack, host, cfg) == 0
        assert os.path.exists(path)
        del cfg["grafana"]["datasource"]
        args.force = True
        for text, kept in (("password: old\n", False), ("# Written by configure_scylla_datasource.py\n", True)):
            smc.write_file(path, text)
            cfg["generation"] = "g-%s" % kept
            cfg["grafana"]["default_theme"] = "dark" if kept else "light"
            cfg["stack"]["extra_flags"] = ["--no-cdc"] if kept else ["--no-cas"]
            host.commands.clear()
            assert apply(args, stack, host, cfg) == 0
            assert "start-all.sh -v" in names(host), names(host)
            assert os.path.exists(path) == kept


def test_thanos_datasource():
    """--no-thanos-datasource, from grafana.thanos_datasource or
    stack.extra_flags, writes thanos.yaml as a file that deletes the data
    source, also when the file is gone, since Grafana keeps the data source.
    Grafana restarts once: on its own, with the stack, or with
    grafana_datasource."""
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        cfg = example()
        assert apply(args, stack, host, cfg) == 0
        path = os.path.join(tmp, "grafana/provisioning/datasources/thanos.yaml")
        smc.write_file(path, "apiVersion: 1\ndatasources:\n- name: thanos\n")
        host.commands.clear()
        cfg["generation"] = "g2"
        cfg["grafana"]["thanos_datasource"] = False
        assert apply(args, stack, host, cfg) == 0
        assert names(host) == ["docker restart"]
        assert yaml.safe_load(open(path)) == {"apiVersion": 1, "deleteDatasources": [{"name": "thanos", "orgId": 1}]}
        # a first apply finds it deleted already
        host.commands.clear()
        args.force = True
        assert apply(args, stack, host, cfg) == 0
        assert "docker restart" not in names(host)
        # with a stack restart, Grafana is not restarted on its own
        smc.write_file(path, "apiVersion: 1\ndatasources:\n- name: thanos\n")
        host.commands.clear()
        assert apply(args, stack, host, cfg) == 0
        assert "docker restart" not in names(host) and "start-all.sh -v" in names(host)
        assert open(path).read() == smc.DELETE_THANOS_DATASOURCE
        args.force = False
        # back to true: the stack restarts, the delete file goes, and
        # start-all.sh writes the data source
        host.commands.clear()
        cfg["generation"] = "g3"
        cfg["grafana"]["thanos_datasource"] = True
        assert apply(args, stack, host, cfg) == 0
        assert "start-all.sh -v" in names(host) and "docker restart" not in names(host)
        assert not os.path.exists(path)
        # with the file gone, the delete file is written all the same; with
        # the Scylla data source changed too, Grafana restarts once
        cfg["generation"] = "g4"
        cfg["grafana"]["thanos_datasource"] = False
        cfg["grafana"]["datasource"]["scylla_password"] = "other"
        host.commands.clear()
        assert apply(args, stack, host, cfg) == 0
        assert names(host) == ["docker restart"] and open(path).read() == smc.DELETE_THANOS_DATASOURCE
        # the flag in stack.extra_flags restarts the stack and deletes it too
        cfg["grafana"]["thanos_datasource"] = True
        cfg["generation"] = "g5"
        assert apply(args, stack, host, cfg) == 0
        smc.write_file(path, "apiVersion: 1\ndatasources:\n- name: thanos\n")
        cfg["stack"]["extra_flags"] = ["--no-thanos-datasource"]
        cfg["generation"] = "g6"
        host.commands.clear()
        assert apply(args, stack, host, cfg) == 0
        assert "start-all.sh -v" in names(host) and "docker restart" not in names(host)
        assert open(path).read() == smc.DELETE_THANOS_DATASOURCE
        # a named stack changes its own Grafana's file, not the main stack's
        main = "apiVersion: 1\ndatasources:\n- name: thanos\n"
        named = os.path.join(tmp, "grafana/stack/2/provisioning/datasources/thanos.yaml")
        smc.write_file(path, main)
        smc.write_file(named, main)
        assert stack.thanos_datasource(["--stack", "2"], True) is None
        assert open(path).read() == main and open(named).read() == smc.DELETE_THANOS_DATASOURCE
        # back to true, a stack restart removes the named stack's delete
        # file, which start-thanos.sh does not replace; other files stay
        stack.thanos_datasource(["--stack", "2"], False)
        assert not os.path.exists(named) and open(path).read() == main
        stack.thanos_datasource(["--stack", "2"], False)
        cfg["stack"]["extra_flags"] = ["--stack", "2"]
        cfg["grafana"]["thanos_datasource"] = False
        cfg["generation"] = "g7"
        assert apply(args, stack, host, cfg) == 0
        assert open(named).read() == smc.DELETE_THANOS_DATASOURCE
        cfg["grafana"]["thanos_datasource"] = True
        cfg["generation"] = "g8"
        host.commands.clear()
        assert apply(args, stack, host, cfg) == 0
        assert "start-all.sh -v" in names(host) and not os.path.exists(named)


def test_pattern_trailing_newline():
    """jsonschema matches a pattern with re.search, where $ also matches before
    a final newline: unit names and Grafana settings reject one too."""
    with tempfile.TemporaryDirectory() as tmp:
        for change in (lambda c: c["systemd"].update({"node-exporter.service\n": "[Service]\n"}),
                       lambda c: c["grafana"]["env"].update({"GF_X\n": "1"})):
            cfg = example()
            change(cfg)
            assert rejected(smc.load, write_config(tmp, cfg))
            cfg = example()
            smc.load(write_config(tmp, cfg))


def test_apply_docker_proxy():
    """docker's proxy is set first. Its docker restart restarts the watcher,
    and the next pass, finding the proxy in place, completes the apply.
    Without the section on either side docker is left alone, and a revert
    keeps the proxy."""
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        cfg = example()
        assert apply(args, stack, host, cfg) == 0
        assert "helper docker-proxy" not in names(host)
        host.commands.clear()
        cfg["generation"] = "g2"
        cfg["docker"] = {"http_proxy": "http://10.0.0.5:3128", "https_proxy": "http://10.0.0.5:3128"}

        def restarts_docker(cmd, **kwargs):
            if cmd[0] == "sudo" and cmd[3] == "docker-proxy":
                stack.run = host.run  # docker is back, with the proxy in place
                raise SystemExit("the watcher is restarted with docker")
            return host.run(cmd, **kwargs)
        stack.run = restarts_docker
        try:
            apply(args, stack, host, cfg)
            raise AssertionError("the pass was not interrupted")
        except SystemExit:
            pass
        assert host.commands == [] and "g2" not in open(os.path.join(tmp, "config-state/applied.yaml")).read()
        # the next pass: the helper finds the proxy unchanged, then the stack starts
        assert apply(args, stack, host, cfg) == 0
        assert traefik_beside(names(host)) == ["helper docker-proxy", "kill-all.sh --traefik", "start-traefik.sh",
                                               "start-all.sh -v", "start-traefik.sh --check"]
        assert host.commands[0][0][-1] == tmp + "/config-build/staging/docker/proxy.env"
        assert json.load(open(os.path.join(tmp, "config-state/status.json")))["generation"] == "g2"
        # a first apply sets it again; the helper restarts docker only on a change
        host.commands.clear()
        args.force = True
        assert apply(args, stack, host, cfg) == 0
        assert names(host)[0] == "helper docker-proxy"
        args.force = False
        # a failed apply is reverted without touching docker
        host.commands.clear()
        args.auto_revert = True
        g2 = copy.deepcopy(cfg)
        cfg["generation"] = "g3"
        cfg["docker"]["http_proxy"] = "http://10.0.0.6:3128"
        checks = []

        def ready_once(argv, c, timeout=None):
            checks.append(c["generation"])
            if len(checks) == 1:
                raise smc.ApplyError("grafana: not ready")
        stack.health = ready_once
        assert apply(args, stack, host, cfg) == 1
        assert json.load(open(os.path.join(tmp, "config-state/status.json")))["state"] == "reverted"
        assert names(host).count("helper docker-proxy") == 1
        args.auto_revert = False
        stack.health = lambda argv, c, timeout=None: None
        # docker kept g3's proxy: writing g2's file again, though it is the
        # applied one, sets g2's proxy, and only once
        stale = os.path.join(tmp, "config-state/proxy.stale")
        assert os.path.exists(stale)
        host.commands.clear()
        assert apply(args, stack, host, g2) == 0
        assert names(host)[0] == "helper docker-proxy" and "start-all.sh -v" in names(host)
        assert names(host).count("helper docker-proxy") == 1 and not os.path.exists(stale)
        host.commands.clear()
        assert apply(args, stack, host, g2) == 0 and host.commands == []
        # a revert to a configuration without the section removes the proxy
        cfg = copy.deepcopy(g2)
        cfg.pop("docker")
        assert apply(args, stack, host, cfg) == 0
        cfg["generation"] = "g3"
        cfg["docker"] = {"http_proxy": "http://10.0.0.6:3128"}
        checks.clear()
        stack.health = ready_once
        args.auto_revert = True
        assert apply(args, stack, host, cfg) == 1 and os.path.exists(stale)
        args.auto_revert = False
        stack.health = lambda argv, c, timeout=None: None
        cfg.pop("docker")
        cfg["generation"] = "g3b"
        host.commands.clear()
        assert apply(args, stack, host, cfg) == 0
        assert host.commands[0][0][3:] == ["docker-proxy", "--remove"] and not os.path.exists(stale)
        assert apply(args, stack, host, g2) == 0
        cfg = g2
        # the section removed: the proxy goes, and the stack starts again
        host.commands.clear()
        cfg["generation"] = "g4"
        cfg.pop("docker")
        assert apply(args, stack, host, cfg) == 0
        assert host.commands[0][0][3:] == ["docker-proxy", "--remove"]
        assert "start-all.sh -v" in names(host)
        # with no section before or after, a first apply leaves docker alone
        host.commands.clear()
        args.force = True
        assert apply(args, stack, host, cfg) == 0
        assert "helper docker-proxy" not in names(host)


def test_root_helper_docker_proxy():
    """The helper installs docker's proxy as a root-only environment file
    with a drop-in that reads it, restarts docker only when either changes
    or when a restart it started did not happen, and refuses a file with
    any other line."""
    with tempfile.TemporaryDirectory() as tmp:
        etc, bin_dir, log = os.path.join(tmp, "etc"), os.path.join(tmp, "bin"), os.path.join(tmp, "systemctl.log")
        os.makedirs(bin_dir)
        # docker's invocation id changes on each restart; "down" makes docker
        # inactive, "fail" makes the restart fail without running
        q = lambda name: shlex.quote(os.path.join(tmp, name))
        smc.write_file(os.path.join(tmp, "id"), "1\n")
        smc.write_file(os.path.join(bin_dir, "systemctl"), """#!/bin/sh
case "$1" in
is-active) [ ! -e {down} ] ;;
show) cat {id} ;;
restart) [ ! -e {fail} ] || exit 1; echo "$*" >> {log}; echo $(( $(cat {id}) + 1 )) > {id} ;;
*) echo "$*" >> {log} ;;
esac
""".format(down=q("down"), fail=q("fail"), id=q("id"), log=shlex.quote(log)), 0o755)
        helper = os.path.join(tmp, "root.sh")
        pending = os.path.join(tmp, "pending")
        text = open("scylla-monitoring-root.sh").read()
        for old, new in (("SYSTEMD_DIR=/etc/systemd/system\n", "SYSTEMD_DIR=%s\n" % etc),
                         ("PENDING=/run/scylla-monitoring-docker-proxy\n", "PENDING=%s\n" % pending)):
            assert old in text
            text = text.replace(old, new)
        smc.write_file(helper, text, 0o755)
        env = dict(os.environ, PATH=bin_dir + ":" + os.environ["PATH"])
        src = os.path.join(tmp, "proxy.env")
        dropin = os.path.join(etc, "docker.service.d/50-scylla-monitoring.conf")
        envfile = os.path.join(etc, "docker.service.d/50-scylla-monitoring.env")
        unit = "[Service]\nEnvironmentFile=%s\n" % envfile

        def run_helper(arg, content=None):
            if content is not None:
                smc.write_file(src, content)
            res = subprocess.run([helper, "docker-proxy", arg], env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, universal_newlines=True)
            calls = open(log).read().splitlines() if os.path.exists(log) else []
            if calls:
                os.remove(log)
            return res.returncode, calls

        good = 'HTTP_PROXY="http://10.0.0.5:3128"\nHTTPS_PROXY="http://u:p@10.0.0.5:3128"\n'
        restart = (0, ["daemon-reload", "restart docker.service"])
        assert run_helper(src, good) == restart
        assert open(envfile).read() == good and os.stat(envfile).st_mode & 0o777 == 0o600
        assert open(dropin).read() == unit
        assert run_helper(src) == (0, [])
        # a drop-in changed by hand is written again
        smc.write_file(dropin, "[Service]\nExecStartPre=/bin/true\n")
        assert run_helper(src) == restart and open(dropin).read() == unit
        for bad in ('ExecStartPre=/bin/sh -c id\n', '[Service]\nHTTP_PROXY="http://a"\n', 'LD_PRELOAD="/x"\n',
                    'HTTP_PROXY="a" LD_PRELOAD="/x"\n', 'NO_PROXY="x"\n', 'HTTP_PROXY=http://a\n',
                    'HTTP_PROXY="http://a\x01b"\n'):
            rc, calls = run_helper(src, bad)
            assert rc != 0 and calls == []
        assert open(envfile).read() == good
        assert run_helper("--remove") == restart
        assert not os.path.exists(os.path.dirname(dropin))
        assert run_helper("--remove") == (0, [])
        assert not os.path.exists(pending)
        # a restart that did not happen runs again, once
        fail = os.path.join(tmp, "fail")
        smc.write_file(fail, "")
        assert run_helper(src, good)[0] != 0 and os.path.exists(pending)
        os.remove(fail)
        assert run_helper(src) == restart and not os.path.exists(pending)
        assert run_helper(src) == (0, [])
        # so does a removal
        smc.write_file(fail, "")
        assert run_helper("--remove")[0] != 0
        os.remove(fail)
        assert run_helper("--remove") == restart and not os.path.exists(pending)
        # a docker that failed to start reads the proxy when it starts: no restart
        smc.write_file(fail, "")
        assert run_helper(src, good)[0] != 0
        os.remove(fail)
        smc.write_file(os.path.join(tmp, "down"), "")
        assert run_helper(src) == (0, []) and not os.path.exists(pending)


def test_env_set():
    """start-grafana.sh passes a GF_* variable from env.sh only when no -c
    value, and no -e/--env in -D or --limit grafana, sets it: docker keeps
    the last -e, and compose lets those win. Only real options count, not
    text inside another value."""
    text = open("start-grafana.sh").read()
    func = text[text.index("env_set() {"):text.index("\n}\n", text.index("env_set() {")) + 3]
    name = "GF_PLUGINS_PREINSTALL_DISABLED"

    def explicit(env=(), docker="", limits=""):
        script = 'declare -A DOCKER_LIMITS; DOCKER_LIMITS[grafana]="$3"; DOCKER_PARAM="$2"\n' \
                 'GRAFANA_ENV_COMMAND=(); for v in $1; do GRAFANA_ENV_COMMAND+=(-e "$v"); done\n' + func + \
                 'env_set ' + name
        return subprocess.run(["bash", "-c", script, "_", " ".join(env), docker, limits]).returncode == 0
    for docker in ("-e %s=false" % name, "--env %s" % name, "--env=%s=false" % name, "-e%s=false" % name,
                   "-e=%s=false" % name, "-te %s=false" % name, "-te%s=false" % name, "-te=%s=false" % name,
                   "--restart=always -e %s" % name):
        assert explicit(docker=docker), docker
        assert explicit(limits=docker), docker
    assert explicit(env=["%s=false" % name])
    for docker in ("", "--label note=%s=false" % name, "-e FOO=%s=false" % name, "-e %s_X=1" % name,
                   "--name %s" % name):
        assert not explicit(docker=docker), docker
    # a -c value holding the text of an option is one value
    assert not explicit(env=["FOO=-e"]) and not explicit(env=["%s_X=1" % name])


GRAFANA_PLUGIN_SETTINGS = ("GF_PLUGINS_PREINSTALL_DISABLED", "GF_PLUGINS_ALLOW_LOADING_UNSIGNED_PLUGINS",
                           "GF_PLUGINS_DISABLE_PLUGINS", "GF_USERS_DEFAULT_THEME", "GF_FEATURE_TOGGLES_ENABLE",
                           "GF_DATABASE_PASSWORD", "GF_SECURITY_ALLOW_EMBEDDING", "GF_SECURITY_DISABLE_GRAVATAR",
                           "GF_AUTH_ANONYMOUS_HIDE_VERSION", "GF_SNAPSHOTS_EXTERNAL_ENABLED")
DISABLED_PLUGINS = ("cloudwatch,elasticsearch,mssql,grafana-postgresql-datasource,influxdb,mysql,"
                    "grafana-pyroscope-datasource,stackdriver,zipkin,opentsdb,jaeger,tempo")


def effective(words, values, names=GRAFANA_PLUGIN_SETTINGS):
    """The value of each name Grafana gets, the last one winning as with docker:
    from NAME=value; for NAME alone, from values (the environment docker runs
    in); for NAME=${VAR}, from values[VAR] (.env)."""
    found = {}
    for word in words:
        name, sep, value = word.partition("=")
        if name not in names:
            continue
        ref = re.match(r"^\$\{(\w+)\}$", value)
        found[name] = values.get(name) if not sep else values.get(ref.group(1)) if ref else value
    return found


def start_grafana(tmp, env_sh, flags, environ):
    """Runs start-grafana.sh in tmp with a docker stub; returns the docker run
    arguments and the GF_* environment docker ran in."""
    for f in ("start-grafana.sh", "versions.sh", "network-lib.sh", "UA.sh"):
        shutil.copy2(f, tmp)
    stubs = os.path.join(tmp, "stubs")
    os.makedirs(stubs)
    scripts = {os.path.join(stubs, "docker"): 'case "$1" in run) printf "%%s\\n" "$@" > "%s"; env | grep "^GF_" > "%s" ;; '
                                             'ps) echo id ;; container|inspect) exit 1 ;; esac' % (
                                                 os.path.join(tmp, "run.args"), os.path.join(tmp, "run.env")),
               os.path.join(stubs, "curl"): "exit 0",
               os.path.join(tmp, "generate-dashboards.sh"): "exit 0",
               os.path.join(tmp, "grafana-datasource.sh"): "exit 0"}
    for path, body in scripts.items():
        with open(path, "w") as f:
            f.write("#!/bin/bash\n" + body + "\n")
        os.chmod(path, 0o755)
    if env_sh is not None:
        with open(os.path.join(tmp, "env.sh"), "w") as f:
            f.write(env_sh)
    subprocess.run(["./start-grafana.sh", "--quick-startup", "-v", "master", "-M", "none"] + flags, cwd=tmp,
                   env=dict(environ, PATH=stubs + ":" + os.environ["PATH"]), stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    args = open(os.path.join(tmp, "run.args")).read().splitlines()
    env = dict(line.partition("=")[::2] for line in open(os.path.join(tmp, "run.env")).read().splitlines())
    return args, env


def test_grafana_plugins():
    """Every GF_* variable env.sh sets reaches the Grafana container, from
    start-grafana.sh and in the compose definition, in place of the stack's
    default, unless a -c value, a -D -e or the environment sets it: with the
    image's env.sh, Grafana preinstalls no plugin and disables the data
    sources the dashboards do not use. The values go by name, so a secret is
    neither on the docker command line nor in the compose file. The plugins
    directory it mounts holds only the plugins monitoring ships."""
    # what git tracks; from a source archive, without git, what is there
    res = subprocess.run(["git", "ls-files", "grafana/plugins"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         universal_newlines=True)
    shipped = {path.split("/")[2] for path in res.stdout.split()} if res.returncode == 0 and res.stdout else \
        set(os.listdir("grafana/plugins"))
    assert sorted(shipped) == ["scylla-plugin"], shipped
    image = open("packer/files/env.sh").read()
    defaults = {"GF_PLUGINS_ALLOW_LOADING_UNSIGNED_PLUGINS": "scylladb-scylla-datasource",
                "GF_USERS_DEFAULT_THEME": "light", "GF_FEATURE_TOGGLES_ENABLE": "dashboardSectionVariables",
                "GF_SECURITY_ALLOW_EMBEDDING": "false", "GF_SECURITY_DISABLE_GRAVATAR": "true",
                "GF_AUTH_ANONYMOUS_HIDE_VERSION": "true", "GF_SNAPSHOTS_EXTERNAL_ENABLED": "false"}
    image_settings = dict(defaults, GF_PLUGINS_PREINSTALL_DISABLED="true", GF_PLUGINS_DISABLE_PLUGINS=DISABLED_PLUGINS)
    mine = 'GF_USERS_DEFAULT_THEME=dark\nGF_FEATURE_TOGGLES_ENABLE=mine\nGF_DATABASE_PASSWORD="s3cret"\n'
    cases = (
        (image, [], {}, image_settings),
        (None, [], {}, defaults),  # no env.sh: Grafana's default, and the stack's
        # env.sh replaces a default the scripts set themselves
        ("GF_PLUGINS_ALLOW_LOADING_UNSIGNED_PLUGINS=other-plugin\n", [], {},
         dict(defaults, GF_PLUGINS_ALLOW_LOADING_UNSIGNED_PLUGINS="other-plugin")),
        ("GF_SNAPSHOTS_EXTERNAL_ENABLED=true\n", [], {}, dict(defaults, GF_SNAPSHOTS_EXTERNAL_ENABLED="true")),
        (image, ["-c", "GF_PLUGINS_PREINSTALL_DISABLED=false"], {},
         dict(image_settings, GF_PLUGINS_PREINSTALL_DISABLED="false")),
        (image, ["-D", "-e GF_PLUGINS_PREINSTALL_DISABLED=false"], {},
         dict(image_settings, GF_PLUGINS_PREINSTALL_DISABLED="false")),
        (image, [], {"GF_PLUGINS_PREINSTALL_DISABLED": "false"},
         dict(image_settings, GF_PLUGINS_PREINSTALL_DISABLED="false")),
        # env.sh replaces the stack's defaults, and a secret stays off the command line
        (mine, [], {}, dict(defaults, GF_USERS_DEFAULT_THEME="dark", GF_FEATURE_TOGGLES_ENABLE="mine",
                            GF_DATABASE_PASSWORD="s3cret")),
        # settings the scripts read themselves keep their flags' precedence
        ("GF_SECURITY_ALLOW_EMBEDDING=true\n", [], {}, dict(defaults, GF_SECURITY_ALLOW_EMBEDDING="true")),
        ("GF_SECURITY_ALLOW_EMBEDDING=true\n", ["--disable-embedding"], {}, defaults),
    )
    import make_compose
    clean_env = {k: v for k, v in os.environ.items() if not k.startswith("GF_")}
    for env_sh, flags, environ, expected in cases:
        with tempfile.TemporaryDirectory() as tmp:
            shell_env = dict(clean_env, **environ)
            args, docker_env = start_grafana(tmp, env_sh, flags, shell_env)
            assert effective(args, docker_env) == expected, (env_sh, flags, environ, effective(args, docker_env))
            assert os.path.join(tmp, "grafana/plugins") + ":/var/lib/grafana/plugins:z" in args, args
            assert not any("s3cret" in a for a in args), args
            env_file = os.path.join(tmp, "env.sh")
            stack = make_compose.build(["-d", os.path.join(tmp, "data"), "-v", "master",
                                        "-s", os.path.join(ROOT, "prometheus/scylla_servers.example.yml")] + flags,
                                       cwd=ROOT, environ=shell_env,
                                       env_file=env_file if env_sh is not None else os.path.join(tmp, "none"))
            grafana = stack.compose["services"]["agraf"]
            assert effective(grafana["environment"], stack.env) == expected, (flags, environ, grafana["environment"])
            assert "s3cret" not in json.dumps(stack.compose), grafana["environment"]
            assert "./grafana/plugins:/var/lib/grafana/plugins:z" in grafana["volumes"]
    # a name-only -e in -D takes env.sh's value, which start-grafana.sh
    # exports for it and compose puts in .env
    with tempfile.TemporaryDirectory() as tmp:
        flags = ["-D", "-e GF_DATABASE_PASSWORD"]
        args, docker_env = start_grafana(tmp, 'GF_DATABASE_PASSWORD="s3cret"\n', flags, clean_env)
        assert effective(args, docker_env)["GF_DATABASE_PASSWORD"] == "s3cret", (args, docker_env)
        assert args.count("GF_DATABASE_PASSWORD") == 1 and not any("s3cret" in a for a in args), args
        stack = make_compose.build(["-d", os.path.join(tmp, "data"), "-v", "master",
                                    "-s", os.path.join(ROOT, "prometheus/scylla_servers.example.yml")] + flags,
                                   cwd=ROOT, environ=clean_env, env_file=os.path.join(tmp, "env.sh"))
        environment = stack.compose["services"]["agraf"]["environment"]
        assert effective(environment, stack.env)["GF_DATABASE_PASSWORD"] == "s3cret", environment
        assert [e.partition("=")[0] for e in environment].count("GF_DATABASE_PASSWORD") == 1, environment
    # the renderer's URLs and token stay the stack's, whatever env.sh sets
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "env.sh"), "w") as f:
            f.write("GF_RENDERING_RENDERER_TOKEN=mine\nGF_RENDERING_SERVER_URL=http://elsewhere/render\n")
        stack = make_compose.build(["-d", os.path.join(tmp, "data"), "-v", "master",
                                    "-s", os.path.join(ROOT, "prometheus/scylla_servers.example.yml")],
                                   cwd=ROOT, environ=clean_env, env_file=os.path.join(tmp, "env.sh"))
        environment = stack.compose["services"]["agraf"]["environment"]
        rendering = effective(environment, stack.env, names=("GF_RENDERING_RENDERER_TOKEN", "GF_RENDERING_SERVER_URL"))
        assert [e.partition("=")[0] for e in environment].count("GF_RENDERING_RENDERER_TOKEN") == 1, environment
        assert "mine" not in stack.env.values(), stack.env
        assert rendering["GF_RENDERING_RENDERER_TOKEN"] == stack.env["GRAFANA_RENDERER_TOKEN"] != "mine", rendering
        assert rendering["GF_RENDERING_SERVER_URL"] != "http://elsewhere/render", rendering


def test_traefik_thanos_port():
    """traefik's 10911 entry point forwards to THANOS_PORT, by default the
    sidecar; the watcher passes tls.thanos_port, and a change reloads traefik."""
    with tempfile.TemporaryDirectory() as tmp:
        for f in ("start-traefik.sh", "versions.sh"):
            shutil.copy2(f, tmp)

        def url(**env):
            res = subprocess.run(["./start-traefik.sh", "--config-only"], cwd=tmp, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, universal_newlines=True,
                                 env=dict(os.environ, PRIVATE_IP="10.0.0.10", **env))
            if res.returncode != 0:
                return None
            conf = yaml.safe_load(open(os.path.join(tmp, "traefik/build/confs/traefik-conf.yml")))
            return conf["http"]["services"]["sidecar1"]["loadBalancer"]["servers"][0]["url"]
        assert url() == "h2c://127.0.0.1:10911"
        assert url(THANOS_PORT="10903") == "h2c://127.0.0.1:10903"
        assert url(THANOS_PORT="70000") is None and url(THANOS_PORT="1;x") is None
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        cfg = example()
        assert apply(args, stack, host, cfg) == 0
        assert host.envs[names(host).index("start-traefik.sh")]["THANOS_PORT"] == "10911"
        host.commands.clear()
        host.envs.clear()
        cfg["generation"] = "g2"
        cfg["tls"]["thanos_port"] = 10903
        assert apply(args, stack, host, cfg) == 0
        assert names(host) == ["start-traefik.sh --reload"] and host.envs[0]["THANOS_PORT"] == "10903"


def test_traefik_syslog():
    """traefik forwards port 1514 to the log collector over TLS, and it is the
    one router that asks for no client certificate; the port is checked with
    the other proxied ports."""
    with tempfile.TemporaryDirectory() as tmp:
        for f in ("start-traefik.sh", "versions.sh"):
            shutil.copy2(f, tmp)
        subprocess.run(["./start-traefik.sh", "--config-only"], cwd=tmp, check=True,
                       env=dict(os.environ, PRIVATE_IP="10.0.0.10"))
        static = yaml.safe_load(open(os.path.join(tmp, "traefik/build/static/traefik.yml")))
        conf = yaml.safe_load(open(os.path.join(tmp, "traefik/build/confs/traefik-conf.yml")))
    assert static["entryPoints"]["syslog"] == {"address": "10.0.0.10:1514"}
    router = conf["tcp"]["routers"]["to-syslog"]
    assert router["entryPoints"] == ["syslog"] and router["rule"] == "HostSNI(`*`)"
    assert conf["tcp"]["services"][router["service"]]["loadBalancer"]["servers"] == [{"address": "127.0.0.1:1514"}]
    options = conf["tls"]["options"]
    assert router["tls"] == {"options": "syslog"} and "clientAuth" not in options["syslog"]
    # every other router keeps the default options, which require a client certificate
    assert options["default"]["clientAuth"]["clientAuthType"] == "RequireAndVerifyClientCert"
    assert all(r["tls"] is True for r in conf["http"]["routers"].values())
    assert "|1514'" in open("start-traefik.sh").read().split("local PORTS=")[1].splitlines()[0]


def test_path_unit():
    """The path unit watches each --config-file of the watcher's unit and
    starts it, and the image installs it."""
    service = open("packer/files/scylla-monitoring-config.service").read()
    path_unit = open("packer/files/scylla-monitoring-config.path").read()
    words = re.search(r"^ExecStart=(.*)$", service, re.M).group(1).split()
    config_files = [words[i + 1] for i, w in enumerate(words[:-1]) if w == "--config-file"]
    assert config_files and re.findall(r"^PathChanged=(.*)$", path_unit, re.M) == config_files
    assert re.findall(r"^Unit=(.*)$", path_unit, re.M) == ["scylla-monitoring-config.service"]
    installer = open("packer/files/scylla_monitoring_install_ami").read()
    assert "'scylla-monitoring-config.path'" in installer and "run('systemctl enable ' + ' '.join(units))" in installer


def quiet(fn, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        return fn(*args), out.getvalue()


def test_several_config_files():
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        a, b = os.path.join(tmp, "a"), os.path.join(tmp, "b")
        os.makedirs(a)
        os.makedirs(b)
        os.makedirs(os.path.join(tmp, "gone"))
        args.state_dir = os.path.join(tmp, "state")
        cfg = example()
        cfg["generation"] = "from-a"
        path_a = write_config(a, cfg)
        cfg["generation"] = "from-b"
        path_b = write_config(b, cfg)
        os.utime(path_a, (1, 1))
        args.config_file = [path_a, path_b, os.path.join(tmp, "missing", "config.yaml")]
        rc, out = quiet(smc.apply_once, args, stack, host.run)
        assert rc == 0 and "several config files exist" in out and "applied generation from-b" in out
        for status_dir in (args.state_dir, a, b):
            name = "status.json" if status_dir == args.state_dir else "scylla-monitoring.status.json"
            path = os.path.join(status_dir, name)
            assert json.load(open(path))["generation"] == "from-b", path
            assert os.stat(path).st_mode & 0o777 == 0o600
        assert not os.path.exists(os.path.join(tmp, "missing"))
        assert os.path.exists(os.path.join(args.state_dir, "applied.yaml"))


def test_status_in_new_config_dir():
    """A config directory the writer just created, 0700: the status appears beside the file after the first apply."""
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        config_dir = os.path.join(tmp, "home", "scylla-monitoring")
        os.makedirs(config_dir, mode=0o700)
        os.chmod(config_dir, 0o700)
        path = write_config(config_dir, example())
        os.chmod(path, 0o600)
        args.config_file = [path]
        rc, _ = quiet(smc.apply_once, args, stack, host.run)
        status = os.path.join(config_dir, "scylla-monitoring.status.json")
        assert rc == 0 and json.load(open(status))["state"] == "applied"
        assert os.stat(status).st_mode & 0o777 == 0o600


def test_run_loop():
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        args.poll_interval = 1
        a, b = os.path.join(tmp, "a"), os.path.join(tmp, "b")
        os.makedirs(a)
        os.makedirs(b)
        args.config_file = [os.path.join(a, "config.yaml"), os.path.join(b, "config.yaml")]
        generations = []
        steps = []

        def step(seconds):
            # each poll: run the next change, then stop when none is left
            if not steps:
                raise StopIteration
            steps.pop(0)()

        def write(directory, generation, mtime):
            cfg = example()
            cfg["generation"] = generation
            path = write_config(directory, cfg)
            os.utime(path, (mtime, mtime))

        stack.apply = lambda old, new, argv, env, previous=None, ran_traefik=False, proxy_stale=False, restart=False: \
            generations.append(new["generation"]) or set()
        stack.sleep = step
        # nothing there yet: the loop waits; then a writes, then b, then a again
        steps += [lambda: None, lambda: write(a, "a1", 100), lambda: write(b, "b1", 200),
                  lambda: write(a, "a2", 300), lambda: None]
        try:
            quiet(smc.run_loop, args, stack, host.run)
        except StopIteration:
            pass
        assert generations == ["a1", "b1", "a2"], generations


def test_run_loop_start():
    """On start, a file that changed while the watcher was down is applied
    whole when the stack is down, and an error does not stop the loop."""
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        args.poll_interval = 1
        cfg = example()
        assert apply(args, stack, host, cfg) == 0
        cfg["generation"] = "g2"
        cfg["targets"]["scylla"][0]["targets"].append("10.0.0.9")
        write_config(args.monitoring_dir, cfg)

        def down(argv, cfg, timeout=None):
            raise smc.ApplyError("prometheus: not ready")
        stack.health = down
        olds = []

        def fake_apply(old, new, argv, env, previous=None, ran_traefik=False, proxy_stale=False, restart=False):
            olds.append(old)
            if len(olds) == 1:
                raise RuntimeError("boom")
            return set()
        stack.apply = fake_apply
        steps = [lambda: write_config(args.monitoring_dir, dict(cfg, generation="g3"))]

        def step(seconds):
            if not steps:
                raise StopIteration
            steps.pop(0)()
        stack.sleep = step
        try:
            quiet(smc.run_loop, args, stack, host.run)
        except StopIteration:
            pass
        # the first pass is a first apply; it fails, and the next change is
        # applied whole too, since the failed one is incomplete
        assert olds == [None, None]
        assert json.load(open(os.path.join(tmp, "config-state/status.json")))["state"] == "applied"


def test_run_loop_internal_error():
    """An unexpected error names the generation of the file being applied,
    once it is known; the loop goes on, and the next file is applied whole."""
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        args.poll_interval = 1
        cfg = example()
        assert apply(args, stack, host, cfg) == 0
        state = os.path.join(tmp, "config-state")
        applied = open(os.path.join(state, "applied.yaml")).read()
        olds = []

        def fake_apply(old, new, argv, env, previous=None, ran_traefik=False, proxy_stale=False, restart=False):
            olds.append(old)
            if new["generation"] == "g2":
                raise RuntimeError("secret value")
            return set()
        stack.apply = fake_apply
        statuses = []

        def status():
            statuses.append(json.load(open(os.path.join(state, "status.json"))))
            assert open(os.path.join(state, "applied.yaml")).read() == applied
            assert os.path.exists(os.path.join(state, "applied.incomplete"))
        load, render = smc.load, smc.render

        def fail(error):
            def raise_(*a, **kw):
                raise error
            return raise_
        steps = [status,
                 # before the file is loaded, its generation is not known
                 lambda: setattr(smc, "load", fail(KeyError("x"))),
                 lambda: write_config(args.monitoring_dir, dict(cfg, generation="g3")),
                 status,
                 lambda: setattr(smc, "load", load),
                 # after it is loaded, an error while preparing it names it
                 lambda: setattr(smc, "render", fail(RuntimeError("secret value"))),
                 lambda: write_config(args.monitoring_dir, dict(cfg, generation="g4")),
                 status,
                 lambda: setattr(smc, "render", render),
                 lambda: write_config(args.monitoring_dir, dict(cfg, generation="g5"))]

        def step(seconds):
            if not steps:
                raise StopIteration
            steps.pop(0)()
        stack.sleep = step
        write_config(args.monitoring_dir, dict(cfg, generation="g2"))
        try:
            quiet(smc.run_loop, args, stack, host.run)
        except StopIteration:
            pass
        finally:
            smc.load, smc.render = load, render
        g2, g3, g4 = statuses
        assert g2["state"] == "failed" and g2["generation"] == g2["applied_generation"] == "g2", g2
        assert g2["error"] == "internal error: RuntimeError", g2
        assert g3["state"] == "failed" and g3["generation"] is None and g3["applied_generation"] is None, g3
        assert g3["error"] == "internal error: KeyError", g3
        assert g4["state"] == "failed" and g4["generation"] == g4["applied_generation"] == "g4", g4
        assert g4["error"] == "internal error: RuntimeError", g4
        final = json.load(open(os.path.join(state, "status.json")))
        assert final["state"] == "applied" and final["generation"] == "g5", final
        assert not os.path.exists(os.path.join(state, "applied.incomplete"))
        # g5 is a first apply, since g2's failed apply left the stack incomplete
        assert len(olds) == 2 and olds[1] is None, olds



@contextlib.contextmanager
def fake_clock(stack):
    """time.monotonic follows a clock that only stack.sleep advances, so the
    logged durations are exact; yields a buffer with stderr."""
    t = [0.0]
    monotonic, smc.time.monotonic = smc.time.monotonic, lambda: t[0]
    stack.sleep = lambda s: t.__setitem__(0, t[0] + s)
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            yield err
    finally:
        smc.time.monotonic = monotonic


def ready_after(polls):
    """An http that answers 200, and for each component in polls only from that poll on."""
    seen = {}

    def http(method, url):
        name = next((n for n in polls if (":%s/" % polls[n][0]) in url), None)
        if name is None:
            return 200
        seen[name] = seen.get(name, 0) + 1
        return 200 if seen[name] >= polls[name][1] else None
    return http


def test_health_logs():
    with tempfile.TemporaryDirectory() as tmp:
        args, stack = make_stack(tmp, FakeHost())
        # grafana answers on its fourth poll, at 6s
        stack.http = ready_after({"grafana": ("3000", 4)})
        with fake_clock(stack) as err:
            stack.health([], {}, timeout=100)
        assert err.getvalue().splitlines() == [
            "health: waiting for prometheus, grafana, alertmanager, loki",
            "health: prometheus ready after 0s",
            "health: alertmanager ready after 0s",
            "health: loki ready after 0s",
            "health: grafana ready after 6s",
            "health: ready after 6s",
        ]


def test_health_logs_pending():
    with tempfile.TemporaryDirectory() as tmp:
        args, stack = make_stack(tmp, FakeHost())
        # loki answers at 40s: one line at 30s, none at every poll
        stack.http = ready_after({"loki": ("3100", 21)})
        with fake_clock(stack) as err:
            stack.health([], {}, timeout=100)
        lines = err.getvalue().splitlines()
        assert [l for l in lines if "still waiting" in l] == ["health: still waiting after 30s for loki"], lines
        assert lines[-2:] == ["health: loki ready after 40s", "health: ready after 40s"]
        # a timeout prints the pending list and raises as before
        stack.http = ready_after({"loki": ("3100", 1000), "grafana": ("3000", 1000)})
        with fake_clock(stack) as err:
            try:
                stack.health([], {}, timeout=5)
            except smc.ApplyError as e:
                assert e.args[0] == "grafana, loki: not ready"
            else:
                raise AssertionError("no timeout")
        assert err.getvalue().splitlines()[-1] == "health: not ready after 6s: grafana, loki"


def steps(text):
    return [l.split()[1] for l in text.splitlines() if l.startswith("apply: ")]


def test_apply_logs_steps():
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        cfg = example()
        args.config_file = [write_config(tmp, cfg)]
        with fake_clock(stack) as err, contextlib.redirect_stdout(io.StringIO()):
            assert smc.apply_once(args, stack, host.run) == 0
        assert steps(err.getvalue()) == ["prepare", "docker_proxy", "move_staged", "systemd_dropins", "install_certs",
                                         "thanos_datasource", "restart_stack", "health", "grafana_password"], err.getvalue()
        # a certificate rotation: only the steps that run
        cfg["generation"] = "g2"
        cfg["tls"]["server_key"] = "-----BEGIN PRIVATE KEY-----\nnew\n-----END PRIVATE KEY-----\n"
        write_config(tmp, cfg)
        with fake_clock(stack) as err, contextlib.redirect_stdout(io.StringIO()):
            assert smc.apply_once(args, stack, host.run) == 0
        assert steps(err.getvalue()) == ["prepare", "move_staged", "install_certs", "reload_traefik", "health"], err.getvalue()


def test_apply_once_summary():
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        cfg = example()
        args.health_timeout = 100
        args.config_file = [write_config(tmp, cfg)]
        stack.http = ready_after({"grafana": ("3000", 2)})
        with fake_clock(stack) as err, contextlib.redirect_stdout(io.StringIO()):
            assert smc.apply_once(args, stack, host.run) == 0
        lines = err.getvalue().splitlines()
        assert lines[0].startswith("picked up %s " % args.config_file[0]) and lines[0].endswith("s after it was written")
        assert lines[-1] == "applied generation %s in 2s (full; actions: docker_proxy, grafana_password, install_certs, " \
                            "restart_stack, systemd_dropins, thanos_datasource)" % cfg["generation"], lines
        # a failed apply
        host = FakeHost(fail=("start-all.sh",))
        os.makedirs(tmp + "/b")
        args, stack = make_stack(tmp + "/b", host)
        args.config_file = [write_config(args.monitoring_dir, cfg)]
        with fake_clock(stack) as err, contextlib.redirect_stdout(io.StringIO()):
            assert smc.apply_once(args, stack, host.run) == 1
        lines = err.getvalue().splitlines()
        assert "apply: restart_stack failed after 0s" in lines, lines
        assert lines[-2].startswith("failed: ")
        assert lines[-1] == "failed generation %s in 0s (full)" % cfg["generation"], lines


def env_stack(tmp, host, env_sh):
    """make_stack for run_loop, with env_sh as env.sh, or none, and no config file yet."""
    args, stack = make_stack(tmp, host)
    if env_sh is not None:
        with open(os.path.join(tmp, "env.sh"), "w") as f:
            f.write(env_sh)
    args.config_file = [os.path.join(tmp, "config", "config.yaml")]
    args.poll_interval = None
    return args, stack


def test_warm_on_boot_ignored():
    """WARM_ON_BOOT=1 in an existing env.sh is ignored: a watcher on a fresh
    host starts no container and runs no check while it waits for the file."""
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        ran = []
        args, stack = env_stack(tmp, host, "WARM_ON_BOOT=1\n")
        stack.run = lambda cmd, **kw: ran.append(cmd) or host.run(cmd, **kw)

        def sleep(seconds):
            raise StopIteration  # after the first poll, which finds no file
        stack.sleep = sleep
        try:
            quiet(smc.run_loop, args, stack, stack.run)
        except StopIteration:
            pass
        assert [c for c in ran if c[0] in ("docker", sys.executable)] == [], ran


def test_poll_interval():
    """--poll-interval, else env.sh's WATCHER_POLL_INTERVAL, else 30."""
    for env_sh, option, expected in ((None, None, 30), ("WATCHER_POLL_INTERVAL=5\n", None, 5),
                                     ("WATCHER_POLL_INTERVAL=5\n", 7, 7), ("WATCHER_POLL_INTERVAL=x\n", None, 30),
                                     ("WATCHER_POLL_INTERVAL=\u00b2\n", None, 30), ("WATCHER_POLL_INTERVAL=0\n", None, 30),
                                     # env.sh output that garbles the variable list: defaults, not an exit
                                     ("echo hi\ncompgen() { echo WATCHER_POLL_INTERVAL; }\nWATCHER_POLL_INTERVAL=5\n",
                                      None, 30)):
        with tempfile.TemporaryDirectory() as tmp:
            host = FakeHost()
            args, stack = env_stack(tmp, host, env_sh)
            args.poll_interval = option
            slept = []

            def sleep(seconds):
                slept.append(seconds)
                raise StopIteration
            stack.sleep = sleep
            try:
                quiet(smc.run_loop, args, stack, host.run)
            except StopIteration:
                pass
            assert slept == [expected], (env_sh, option, slept)


def test_traefik_parallel():
    """traefik starts while start-all.sh runs, and restart_stack waits for
    both; under quick startup it starts without its wait; a traefik that
    fails fails the restart."""
    with tempfile.TemporaryDirectory() as tmp:
        host = FakeHost()
        args, stack = make_stack(tmp, host)
        traefik_started, start_all_started = threading.Event(), threading.Event()
        log = []

        def run(cmd, **kwargs):
            if cmd == ["./start-traefik.sh", "--check"]:
                log.append("check")
            elif cmd[0] == "./start-traefik.sh":
                traefik_started.set()
                # start-all.sh starts before traefik is done
                log.append("traefik overlaps start-all" if start_all_started.wait(5) else "traefik alone")
                log.append("traefik done")
            if cmd[0] == "./start-all.sh":
                start_all_started.set()
                assert traefik_started.wait(5)
                log.append("start-all done")
            return host.run(cmd, **kwargs)
        stack.run = run
        cfg = example()
        cfg["stack"]["quick_startup"] = True
        argv, env = smc.normalize(cfg, stack.dirs)
        stack.restart_stack(argv, env, cfg, first=True, traefik=True)
        # the exposure check runs again once both are done
        assert sorted(log[:-1]) == ["start-all done", "traefik done", "traefik overlaps start-all"] and \
            log[-1] == "check", log
        # the exposure check runs again once start-all.sh is done
        assert [c for c, _ in host.commands if c[0] == "./start-traefik.sh"] == [
            ["./start-traefik.sh", "--quick-startup"], ["./start-traefik.sh", "--check"]]
        check = next(e for (c, _), e in zip(host.commands, host.envs) if c[-1] == "--check")
        assert check["PRIVATE_IP"] == cfg["tls"]["listen_ip"]
        # without quick startup, start-traefik.sh waits for traefik
        host.commands.clear()
        cfg["stack"]["quick_startup"] = False
        argv, env = smc.normalize(cfg, stack.dirs)
        stack.run = host.run
        stack.restart_stack(argv, env, cfg, first=True, traefik=True)
        assert [c for c, _ in host.commands if c[0] == "./start-traefik.sh"] == [
            ["./start-traefik.sh"], ["./start-traefik.sh", "--check"]]
        # services published outside loopback, or on the host network where
        # -A does not apply: traefik starts after them, so start-traefik.sh
        # reports the exposure instead of racing for the ports
        for bind, flags in ((None, []), ("0.0.0.0", []), ("127.0.0.1", ["-l"]),
                            ("127.0.0.1", ["-D", "--net=host"])):
            host.commands.clear()
            c = copy.deepcopy(cfg)
            c["stack"].pop("bind_address", None)
            if bind:
                c["stack"]["bind_address"] = bind
            c["stack"]["extra_flags"] = flags
            argv, env = smc.normalize(c, stack.dirs)
            stack.restart_stack(argv, env, c, first=True, traefik=True)
            assert [n for n in names(host) if n != "kill-all.sh --traefik"] == ["start-all.sh -v", "start-traefik.sh"], \
                (bind, flags, names(host))
        # the same with --net=host from env.sh's DOCKER_PARAM, which a -D
        # replaces, as in start-all.sh: no docker_args
        with open(os.path.join(tmp, "env.sh"), "w") as f:
            f.write('DOCKER_PARAM="--net=host"\n')
        host.commands.clear()
        c = copy.deepcopy(cfg)
        c["stack"].pop("docker_args", None)
        argv, env = smc.normalize(c, stack.dirs)
        stack.restart_stack(argv, env, c, first=True, traefik=True)
        assert [n for n in names(host) if n != "kill-all.sh --traefik"] == ["start-all.sh -v", "start-traefik.sh"], \
            names(host)
        # an env.sh that cannot be read: the order that is safe either way,
        # worked out before kill-all.sh stops anything
        with open(os.path.join(tmp, "env.sh"), "w") as f:
            f.write("echo hi\ncompgen() { echo DOCKER_PARAM; }\nDOCKER_PARAM=x\n")
        host.commands.clear()
        argv, env = smc.normalize(cfg, stack.dirs)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            stack.restart_stack(argv, env, cfg, first=True, traefik=True)
        assert names(host) == ["kill-all.sh --traefik", "start-all.sh -v", "start-traefik.sh"], names(host)
        assert "warning: cannot read env.sh: IndexError; traefik starts after the stack" in err.getvalue(), err.getvalue()
        # -h among env.sh's option words, on which make_compose.options exits
        with open(os.path.join(tmp, "env.sh"), "w") as f:
            f.write('SPECIFIC_SOLUTION="-h"\n')
        host.commands.clear()
        c = copy.deepcopy(cfg)
        c["stack"].pop("docker_args", None)
        argv, env = smc.normalize(c, stack.dirs)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            stack.restart_stack(argv, env, c, first=True, traefik=True)
        assert names(host) == ["kill-all.sh --traefik", "start-all.sh -v", "start-traefik.sh"], names(host)
        os.remove(os.path.join(tmp, "env.sh"))
        cfg["stack"]["bind_address"] = "127.0.0.1"
        argv, env = smc.normalize(cfg, stack.dirs)
        # a failed traefik fails the restart; start-all.sh's failure wins
        for fail, error in ((("start-traefik.sh",), "start-traefik.sh failed"),
                            (("start-traefik.sh", "start-all.sh"), "start-all.sh failed")):
            stack.run = FakeHost(fail=fail).run
            try:
                stack.restart_stack(argv, env, cfg, first=True, traefik=True)
                raise AssertionError("no failure")
            except smc.ApplyError as e:
                assert e.args[0] == error, e.args


def test_health_traefik():
    """health waits for traefik's ping beside the others, and a traefik that
    never answers fails it with traefik pending."""
    with tempfile.TemporaryDirectory() as tmp:
        args, stack = make_stack(tmp, FakeHost())
        cfg = {"tls": {"enabled": True}}
        stack.http = ready_after({"traefik": ("8080", 3)})
        with fake_clock(stack) as err:
            stack.health([], cfg, timeout=100)
        lines = err.getvalue().splitlines()
        assert lines[0] == "health: waiting for prometheus, grafana, alertmanager, loki, traefik", lines
        assert lines[-2:] == ["health: traefik ready after 4s", "health: ready after 4s"], lines
        stack.http = ready_after({"traefik": ("8080", 1000)})
        with fake_clock(stack) as err:
            try:
                stack.health([], cfg, timeout=5)
                raise AssertionError("no timeout")
            except smc.ApplyError as e:
                assert e.args[0] == "traefik: not ready"
        assert err.getvalue().splitlines()[-1] == "health: not ready after 6s: traefik"


def test_start_traefik_quick_startup():
    """start-traefik.sh --quick-startup starts traefik and runs no probe;
    without it, the probe runs."""
    with tempfile.TemporaryDirectory() as tmp:
        for f in ("start-traefik.sh", "versions.sh"):
            shutil.copy2(f, tmp)
        stubs, certs = os.path.join(tmp, "stubs"), os.path.join(tmp, "certs")
        os.makedirs(stubs)
        os.makedirs(certs)
        for f in ("server.crt", "server.key", "rootCA.crt"):
            open(os.path.join(certs, f), "w").close()
        calls = os.path.join(tmp, "calls")
        for name, body in (("ip", 'echo "2: eth0    inet 10.0.0.10/24 scope global eth0"'),
                           ("ss", 'echo "State Recv-Q Send-Q Local Address:Port Peer Address:Port"'),
                           ("docker", '[ "$1 $2" = "info --format" ] && echo json-file; exit 0'),
                           ("curl", 'echo curl >> "%s"; printf 200' % calls)):
            path = os.path.join(stubs, name)
            with open(path, "w") as f:
                f.write("#!/bin/bash\n" + body + "\n")
            os.chmod(path, 0o755)
        env = dict(os.environ, PATH=stubs + ":" + os.environ["PATH"], PRIVATE_IP="10.0.0.10", CERT_DIR=certs)

        def start(*flags):
            if os.path.exists(calls):
                os.remove(calls)
            res = subprocess.run(["./start-traefik.sh"] + list(flags), cwd=tmp, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
            assert res.returncode == 0, res.stdout
            return open(calls).read().split() if os.path.exists(calls) else []
        assert start("--quick-startup") == []
        assert start() == ["curl"]


def test_env_ports():
    """env.sh moves a component's port, or runs no Loki or Alertmanager, for
    the health check, the reloads, the Grafana container lookup and the port
    check as it does for start-all.sh, in start-all.sh and in compose mode;
    an option wins over env.sh, and an env.sh that cannot be read leaves the
    options and the defaults."""
    import make_compose
    for compose in (False, True):
        with tempfile.TemporaryDirectory() as tmp:
            host = FakeHost()
            args, stack = make_stack(tmp, host)
            stack.default_compose = compose

            def build(argv, environ, cwd):
                result = make_compose.Stack()
                result.compose = {"services": {}}
                result.commands = [["./prometheus-config.sh", "-m", "aalert:9093"]]
                return result
            stack.compose_build = build
            cfg = example()
            cfg["tls"]["enabled"] = False
            assert apply(args, stack, host, cfg) == 0
            dirs = smc.make_dirs(args)
            argv, _ = smc.normalize(cfg, dirs)
            env_file = os.path.join(tmp, "env.sh")
            calls, probes = [], []
            stack.http = lambda method, url: calls.append((method, re.search(r":(\d+)(/.*)", url).groups())) or 200
            stack.listening = lambda h, port: probes.append(port) or True

            def seen(env):
                """With env as env.sh: the ports the health check asks, by
                component, and the ports the port check probes."""
                smc.write_file(env_file, env)
                calls.clear()
                probes.clear()
                assert quiet(smc.stack_up, dirs, stack)[0] is True
                assert quiet(smc.container_down, dirs, stack)[0] is False
                paths = {"/-/ready": "prometheus", "/api/health": "grafana", "/ready": "loki"}
                health = {}
                for _, (port, path) in calls:
                    # Prometheus and Alertmanager share a ready path
                    name = "alertmanager" if path == "/-/ready" and "prometheus" in health else paths[path]
                    health[name] = port
                # the port check probes every component the health check waits for
                assert set(health.values()) <= set(probes), (env, health, probes)
                return health

            def reloaded(name):
                calls.clear()
                stack.reload(argv, name)
                return calls

            defaults = {"prometheus": "9090", "grafana": "3000", "alertmanager": "9093", "loki": "3100"}
            assert seen("") == defaults
            for env, moved in (
                    ("PROMETHEUS_PORT=9091\n", {"prometheus": "9091"}),
                    # start-all.sh keeps GRAFANA_PORT as its flag
                    ('GRAFANA_PORT="-g 3001"\n', {"grafana": "3001"}),
                    ("ALERTMANAGER_PORT=9094\n", {"alertmanager": "9094"}),
                    ('ALERTMANAGER_PORT_CMD="-p 9095"\n', {"alertmanager": "9095"}),
                    ("LOKI_PORT=3101\n", {"loki": "3101"}),
                    ('LOKI_PORT_CMD="-p 3102"\n', {"loki": "3102"}),
                    # a value attached to its option, as getopts takes it
                    ('ALERTMANAGER_PORT_CMD="-p9095"\nLOKI_PORT_CMD="-p3102"\n',
                     {"alertmanager": "9095", "loki": "3102"})):
                assert seen(env) == dict(defaults, **moved), env
            # an empty RUN_LOKI runs Loki, as for start-all.sh
            assert seen("RUN_LOKI=\n") == defaults
            no_loki = {k: v for k, v in defaults.items() if k != "loki"}
            assert seen("RUN_LOKI=0\n") == no_loki
            assert "12345" not in probes  # nor its log collector
            assert seen("SKIP_ALERTMANAGER=1\n") == {k: v for k, v in defaults.items() if k != "alertmanager"}

            # the reloads go to the moved ports
            smc.write_file(env_file, "PROMETHEUS_PORT=9091\nALERTMANAGER_PORT=9094\n")
            assert reloaded("prometheus") == [("POST", ("9091", "/-/reload"))]
            assert reloaded("alertmanager") == [("POST", ("9094", "/-/reload"))]
            # and a changed Alertmanager configuration reloads it there, or
            # nothing when env.sh runs no Alertmanager
            for n, (env, expected) in enumerate((("ALERTMANAGER_PORT=9094\n", [("POST", ("9094", "/-/reload"))]),
                                                 ("SKIP_ALERTMANAGER=1\n", []))):
                smc.write_file(env_file, env)
                cfg["alertmanager_config"]["receivers"] = [{"name": "r%d" % n}]
                cfg["alertmanager_config"]["route"] = {"receiver": "r%d" % n}
                cfg["generation"] = "am%d" % n
                calls.clear()
                assert apply(args, stack, host, cfg) == 0
                assert [c for c in calls if c[0] == "POST"] == expected, (env, calls)

            # kill-all.sh, which does not read env.sh, is given its ports, which
            # name the containers; an option wins over env.sh
            smc.write_file(env_file, 'PROMETHEUS_PORT=9091\nGRAFANA_PORT="-g 3001"\nALERTMANAGER_PORT=9094\n'
                                     'LOKI_PORT_CMD="-p 3102 -t 9081"\nALLOY_PORT=12346\n')
            host.commands.clear()
            stack.kill_all(argv + ["-g", "3002"], False)
            assert host.commands[-1][0] == ["./kill-all.sh", "-p", "9091", "-g", "3002", "-m", "9094", "--loki-port",
                                            "3102", "--promtail-port", "9081", "--alloy-port", "12346"]
            os.remove(env_file)
            stack.kill_all(argv, False)
            assert host.commands[-1][0] == ["./kill-all.sh"]
            # the Grafana container, which start-grafana.sh names after its port
            smc.write_file(env_file, 'GRAFANA_PORT="-g 3001"\n')
            lookups = []
            run = stack.run
            stack.run = lambda cmd, **kw: lookups.append(cmd[-1]) or run(cmd, **kw)
            stack.grafana_name(argv)
            # an option wins over env.sh
            stack.grafana_name(argv + ["-g", "3002"])
            assert lookups == ["3001", "3002"], lookups
            stack.run = run
            smc.write_file(env_file, "PROMETHEUS_PORT=9091\nLOKI_PORT=3101\nSKIP_ALERTMANAGER=1\n")
            assert stack.components(argv + ["-p", "9092", "--loki-port", "3103"]) == [
                ("prometheus", "9092", "/-/ready"), ("grafana", "3000", "/api/health"), ("loki", "3103", "/ready")]
            # under host networking Loki listens on 3100, whatever its port
            assert ("loki", "3100", "/ready") in stack.components(argv + ["-l"])
            # a secondary stack takes the ports versions.sh assigns it
            assert stack.components(argv + ["--stack", "2"]) == [
                ("prometheus", "9052", "/-/ready"), ("grafana", "3002", "/api/health")]

            # an env.sh that cannot be read, or holds -h, on which
            # make_compose.py exits: the options and the defaults
            for env, error in (("echo hi\ncompgen() { echo PROMETHEUS_PORT; }\nPROMETHEUS_PORT=9091\n", "IndexError"),
                               ('PROMETHEUS_PORT=9091\nLOKI_PORT_CMD="-h"\n', "SystemExit")):
                smc.write_file(env_file, env)
                components, out = quiet(stack.components, argv + ["-g", "3002"])
                assert [c[1] for c in components] == ["9090", "3002", "9093", "3100"], (env, components)
                assert out.endswith("warning: cannot read env.sh: %s; using the options and the default ports\n"
                                    % error), out

            # BIND_ADDRESS, which holds the address with its colon, moves the
            # address the health check, the reloads and the port check use;
            # -A wins over it
            def addresses(argv):
                """The addresses the health check and the reloads ask, and
                the port check probes."""
                urls, hosts = [], []
                stack.http = lambda method, url: urls.append(url) or 200
                stack.listening = lambda h, port: hosts.append(h) or True
                assert quiet(smc.stack_up, dirs, stack)[0] is True
                stack.reload(argv, "prometheus")
                stack.reload(argv, "alertmanager")
                assert quiet(smc.container_down, dirs, stack)[0] is False
                assert len(urls) == 6 and hosts, (urls, hosts)
                return {re.match(r"http://([^:]+):", u).group(1) for u in urls} | set(hosts)

            smc.write_file(env_file, "BIND_ADDRESS=10.1.1.1:\n")
            assert "-A" in argv and addresses(argv) == {"127.0.0.1"}  # the file's -A
            cfg["stack"].pop("bind_address")
            cfg["generation"] = "bind"
            assert apply(args, stack, host, cfg) == 0
            argv, _ = smc.normalize(cfg, dirs)
            assert "-A" not in argv and addresses(argv) == {"10.1.1.1"}
            assert stack.host(argv + ["-A", "10.2.2.2"]) == "10.2.2.2"
            # on the host network no port is published: BIND_ADDRESS does not apply
            assert stack.host(argv + ["-l"]) == "127.0.0.1"
            assert stack.host(argv + ["-l", "-A", "10.2.2.2"]) == "10.2.2.2"
            # every address, and no BIND_ADDRESS: the loopback address
            smc.write_file(env_file, "BIND_ADDRESS=0.0.0.0:\n")
            assert stack.host(argv) == "127.0.0.1"
            os.remove(env_file)
            assert stack.host(argv) == "127.0.0.1"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ok")


def test_default_rack():
    """A series with no rack gets its dc as the rack, in every job that scrapes a Scylla node."""
    for template in ("prometheus/prometheus.yml.template", "prometheus/prometheus.consul.yml.template"):
        jobs = {j["job_name"]: j for j in yaml.safe_load(open(template))["scrape_configs"]}
        for name in ("scylla", "node_exporter", "manager_agent"):
            rule = jobs[name]["metric_relabel_configs"][0]
            assert rule["source_labels"] == ["rack", "dc"] and rule["target_label"] == "rack"
            assert re.fullmatch(rule["regex"], ";dc1").expand(rule["replacement"].replace("${1}", r"\1")) == "dc1"
            assert not re.fullmatch(rule["regex"], "rack1;dc1") and not re.fullmatch(rule["regex"], ";")

// SPDX-FileCopyrightText: 2026 Kevin Stenzel
//
// SPDX-License-Identifier: GPL-3.0-or-later

package discovery

import (
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"net/netip"
	"os"
	"os/exec"
	"reflect"
	"slices"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"adminhelper-agent/internal/allowlist"
	"adminhelper-agent/internal/probe"
)

// TestMain doubles as a process that exits with the code DISCOVERY_TEST_EXIT names: exitError's
// real *exec.ExitError on every platform.
func TestMain(m *testing.M) {
	if code := os.Getenv("DISCOVERY_TEST_EXIT"); code != "" {
		n, _ := strconv.Atoi(code)
		os.Exit(n)
	}
	os.Exit(m.Run())
}

// exitError is the error of a tool that exited with code.
func exitError(t *testing.T, code int) error {
	t.Helper()
	cmd := exec.Command(os.Args[0], "-test.run=^$")
	cmd.Env = append(os.Environ(), "DISCOVERY_TEST_EXIT="+strconv.Itoa(code))
	err := cmd.Run()
	var exitErr *exec.ExitError
	if !errors.As(err, &exitErr) || exitErr.ExitCode() != code {
		t.Fatalf("helper process: %v, want exit %d", err, code)
	}
	return err
}

// fakeHost is a stubbed host: its tools by name (one not named is not installed), the paths that
// exist, its listeners and their processes, the containers its processes run in and the protocols
// of its ports.
type fakeHost struct {
	mu         sync.Mutex
	tools      map[string]func(args []string) ([]byte, error)
	calls      [][]string
	paths      map[string]bool
	stat       func(path string) (os.FileInfo, error)
	listeners  []probe.Listener
	listenErr  error
	processes  map[int32]string
	cgroups    map[int32]probe.Cgroups
	cgroupRead map[int32]int
	protocols  map[uint16]string
	listening  map[int32][]uint16
	recognize  func(ctx context.Context, port uint16) (string, error)
	recognized []uint16
	vhosts     []probe.Vhost
	vhostErr   error
	shares     []probe.NetMount
	shareErr   error
}

func stubHost(t *testing.T) *fakeHost {
	t.Helper()
	h := &fakeHost{
		tools:      map[string]func([]string) ([]byte, error){},
		paths:      map[string]bool{systemdDir: true},
		processes:  map[int32]string{},
		cgroups:    map[int32]probe.Cgroups{},
		cgroupRead: map[int32]int{},
		protocols:  map[uint16]string{},
		listening:  map[int32][]uint16{},
	}
	oldLinux, oldMarker, oldRun, oldStat, oldList, oldName, oldRecognize, oldCgroups, oldListening :=
		linuxHost, markerHost, runTool, statPath, listSockets, processName, recognizePort, cgroupsOf, containerListening
	oldWindows, oldServices, oldVhosts, oldShares := windowsHost, listServices, webVhosts, netMounts
	oldFreeBSD, oldRCUnits := freebsdHost, listRCUnits
	oldResolve := resolvePath
	t.Cleanup(func() {
		resolvePath = oldResolve
		webVhosts, netMounts = oldVhosts, oldShares
		linuxHost, markerHost, runTool, statPath, listSockets, processName, recognizePort, cgroupsOf, containerListening =
			oldLinux, oldMarker, oldRun, oldStat, oldList, oldName, oldRecognize, oldCgroups, oldListening
		windowsHost, listServices = oldWindows, oldServices
		freebsdHost, listRCUnits = oldFreeBSD, oldRCUnits
	})
	linuxHost, markerHost, windowsHost, freebsdHost = true, true, false, false
	listServices = func() ([]Unit, error) {
		t.Error("the Windows services listed off Windows")
		return nil, nil
	}
	listRCUnits = func(context.Context) ([]probe.RCUnit, bool, error) {
		t.Error("the rc.d services listed off FreeBSD")
		return nil, false, nil
	}
	runTool = func(_ context.Context, _ time.Duration, name string, args ...string) ([]byte, error) {
		h.mu.Lock()
		h.calls = append(h.calls, append([]string{name}, args...))
		if !allowlist.Allowed(name, args) {
			t.Errorf("call %q is not on the command allowlist", append([]string{name}, args...))
		}
		tool, ok := h.tools[name]
		h.mu.Unlock()
		if !ok {
			return nil, exec.ErrNotFound
		}
		return tool(args)
	}
	resolvePath = func(p string) (string, error) { return p, nil }
	statPath = func(p string) (os.FileInfo, error) {
		if h.stat != nil {
			return h.stat(p)
		}
		if h.paths[p] {
			return nil, nil
		}
		return nil, fs.ErrNotExist
	}
	listSockets = func(context.Context) ([]probe.Listener, error) { return h.listeners, h.listenErr }
	webVhosts = func(context.Context) ([]probe.Vhost, error) { return h.vhosts, h.vhostErr }
	netMounts = func() ([]probe.NetMount, error) { return h.shares, h.shareErr }
	processName = func(_ context.Context, pid int32) string { return h.processes[pid] }
	cgroupsOf = func(pid int32) probe.Cgroups {
		h.mu.Lock()
		defer h.mu.Unlock()
		h.cgroupRead[pid]++
		return h.cgroups[pid]
	}
	containerListening = func(pid int32) ([]uint16, error) {
		ports, ok := h.listening[pid]
		if !ok {
			return nil, errors.New("no such process")
		}
		return ports, nil
	}
	recognizePort = func(ctx context.Context, port uint16) (string, error) {
		h.mu.Lock()
		h.recognized = append(h.recognized, port)
		h.mu.Unlock()
		if h.recognize != nil {
			return h.recognize(ctx, port)
		}
		if name, ok := h.protocols[port]; ok {
			return name, nil
		}
		return "", errors.New("connection refused")
	}
	return h
}

// answer has the tool name answer out and err.
func (h *fakeHost) answer(name, out string, err error) {
	h.tools[name] = func([]string) ([]byte, error) { return []byte(out), err }
}

// called returns the calls of the tool name.
func (h *fakeHost) called(name string) [][]string {
	h.mu.Lock()
	defer h.mu.Unlock()
	var calls [][]string
	for _, c := range h.calls {
		if c[0] == name {
			calls = append(calls, c[1:])
		}
	}
	return calls
}

func listener(addr string, port uint16, pid int32) probe.Listener {
	return probe.Listener{Addr: netip.MustParseAddr(addr), Port: port, PID: pid}
}

func port16(p uint16) *uint16 { return &p }

var (
	idWeb  = strings.Repeat("a", 64)
	idHost = strings.Repeat("b", 64)
	idOld  = strings.Repeat("c", 64)
)

// scope is the cgroup docker runs the container id in, under cgroup v2 and the systemd driver.
func scope(id string) probe.Cgroups {
	return probe.Cgroups{"0:": "/system.slice/docker-" + id + ".scope"}
}

const units = `cron.service loaded active running Regular background program processing daemon
nginx.service loaded active running A high performance web server
ghost.service not-found inactive dead ghost.service
postfix.service masked inactive dead postfix.service
short line
`

// inspectJSON has the shape `docker inspect` printed on a Docker host (Engine API v1.47).
var inspectJSON = `[
 {"Id": "` + idWeb + `", "Name": "/web",
  "Config": {"Image": "nginx:1.27", "Env": ["SECRET=x"], "Cmd": ["nginx", "-g", "daemon off;"],
   "Labels": {"com.docker.compose.project": "site", "com.docker.compose.service": "web", "other": "x"}},
  "State": {"Status": "running", "Pid": 4100, "Health": {"Status": "healthy"}},
  "HostConfig": {"NetworkMode": "site_default"},
  "NetworkSettings": {"Ports": {
   "80/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}, {"HostIp": "::", "HostPort": "8080"}],
   "443/tcp": null,
   "53/udp": [{"HostIp": "127.0.0.1", "HostPort": "5353"}]}},
  "Mounts": [{"Destination": "/var/www"}, {"Destination": "/etc/nginx"}, {"Destination": "/var/www"}]},
 {"Id": "` + idHost + `", "Name": "/hostnet", "Config": {"Image": "example/hostnet:2", "Labels": null},
  "State": {"Status": "running", "Pid": 4200, "Health": null}, "HostConfig": {"NetworkMode": "host"},
  "NetworkSettings": {"Ports": {}}, "Mounts": []},
 {"Id": "` + idOld + `", "Name": "/old", "Config": {"Image": "busybox", "Labels": {}},
  "State": {"Status": "exited"}, "NetworkSettings": {"Ports": {}}, "Mounts": []}
]`

// wholeHost is a host with something of everything: units, containers on their own network and the
// host's, listeners of all kinds, markers by path and by package.
func wholeHost(t *testing.T) *fakeHost {
	h := stubHost(t)
	h.vhosts = []probe.Vhost{{Server: "nginx", Name: "cloud.example.org", Port: 443, TLS: true, App: "nextcloud"}}
	h.answer("systemctl", units, nil)
	h.answer("docker", "", nil)
	h.tools["docker"] = func(args []string) ([]byte, error) {
		if args[0] == "ps" {
			return []byte(idWeb + "\n" + idHost + "\n" + idOld + "\n"), nil
		}
		return []byte(inspectJSON), nil
	}
	h.listeners = []probe.Listener{
		listener("0.0.0.0", 8080, 100), listener("::", 8080, 101),
		listener("0.0.0.0", 22, 1),
		listener("127.0.0.1", 631, 5),
		listener("192.0.2.10", 9000, 200),
		listener("0.0.0.0", 2525, 300),
		listener("0.0.0.0", 9100, 400),
		listener("0.0.0.0", 80, 500), listener("0.0.0.0", 80, 501), listener("::", 80, 500),
		listener("192.0.2.10", 9001, 201),
		listener("127.0.0.1", 7000, 600),
	}
	h.processes = map[int32]string{100: "docker-proxy", 101: "docker-proxy", 1: "sshd", 5: "cupsd",
		200: "hostapp", 201: "hostapp", 300: "mariadbd", 400: "node_exporter", 500: "nginx", 501: "nginx",
		600: "lookalike"}
	hostWorker := probe.Cgroups{"0:": scope(idHost)["0:"] + "/worker"}
	h.cgroups = map[int32]probe.Cgroups{4100: scope(idWeb), 4200: scope(idHost), 200: scope(idHost),
		201: hostWorker, 100: scope(idWeb),
		// Service units: under cgroup v2, below a unit, under v1.
		1: {"0:": "/system.slice/ssh.service"}, 500: {"0:": "/system.slice/nginx.service"},
		501: {"0:": "/system.slice/nginx.service/worker"},
		300: {"12:pids": "/system.slice/mariadb.service", "1:name=systemd": "/system.slice/mariadb.service"},
		// A cgroup a user may create in the subtree delegated to them, named like the container's.
		600: {"0:": "/user.slice/user-1000.slice/user@1000.service/docker-" + idHost + ".scope"}}
	h.protocols = map[uint16]string{80: "http", 8080: "http", 22: "ssh", 2525: "smtp", 9100: "http", 631: "http"}
	// In web's network namespace; hostnet's is the host's, never asked.
	h.listening = map[int32][]uint16{4100: {80, 8000}, 4200: {9999}}
	h.paths["/etc/nginx"] = true
	dpkgExit1 := exitError(t, 1)
	// foo is wanted, not installed (in); redis-server removed, its configuration kept (rc).
	h.answer("dpkg-query", "nginx\tii \nfoo\tin \nredis-server\trc \n", dpkgExit1)
	return h
}

var wholeMarkers = []probe.Marker{
	{ID: "nginx", Paths: []string{"/etc/nginx"}, Packages: []string{"nginx"}},
	{ID: "redis", Paths: []string{"/etc/redis"}, Packages: []string{"redis-server"}},
	{ID: "pkgonly", Packages: []string{"foo"}},
}

// wholeSections is what Complete says of a discovery that read every section whole.
func wholeSections() map[string]bool {
	return map[string]bool{"units": true, "containers": true, "sockets": true, "markers": true, "vhosts": true, "shares": true, "ports": true}
}

func TestRunDiscoversTheHost(t *testing.T) {
	h := wholeHost(t)

	inv := Run(context.Background(), wholeMarkers)

	if inv.Partial || !reflect.DeepEqual(inv.Complete, wholeSections()) {
		t.Errorf("partial %v, complete %v: want a whole discovery", inv.Partial, inv.Complete)
	}
	if inv.TS == 0 || inv.DurationMS < 0 {
		t.Errorf("ts %d, duration_ms %d: want the start and the time it took", inv.TS, inv.DurationMS)
	}
	wantUnits := []Unit{{"cron.service", "active", "running"}, {"nginx.service", "active", "running"},
		{"postfix.service", "inactive", "dead"}}
	if !reflect.DeepEqual(inv.Units, wantUnits) {
		t.Errorf("units = %+v, want %+v (a unit not found is none)", inv.Units, wantUnits)
	}
	if got := h.called("systemctl"); !reflect.DeepEqual(got, [][]string{{"list-units", "--type=service", "--all",
		"--full", "--no-legend", "--plain", "--no-pager"}}) {
		t.Errorf("systemctl calls = %q", got)
	}
	wantContainers := []Container{
		{ID: idHost, Name: "hostnet", Image: "example/hostnet:2", State: "running",
			Ports: []ContainerPort{}, Mounts: []string{}, pid: 4200},
		{ID: idOld, Name: "old", Image: "busybox", State: "exited", Ports: []ContainerPort{}, Mounts: []string{}},
		{ID: idWeb, Name: "web", Image: "nginx:1.27", ComposeProject: "site", ComposeService: "web",
			State: "running", Health: "healthy",
			Ports:  []ContainerPort{{53, port16(5353), "udp"}, {80, port16(8080), "tcp"}, {443, nil, "tcp"}},
			Mounts: []string{"/etc/nginx", "/var/www"}, Listening: []uint16{80, 8000}, pid: 4100,
			binds: []netip.AddrPort{netip.MustParseAddrPort("0.0.0.0:8080"), netip.MustParseAddrPort("[::]:8080")}},
	}
	if !reflect.DeepEqual(inv.Containers, wantContainers) {
		t.Errorf("containers =\n%+v\nwant\n%+v", inv.Containers, wantContainers)
	}
	if got := h.called("docker"); len(got) != 2 || !reflect.DeepEqual(got[0], []string{"ps", "--all", "--quiet", "--no-trunc"}) ||
		!reflect.DeepEqual(got[1], []string{"inspect", "--type", "container", idWeb, idHost, idOld}) {
		t.Errorf("docker calls = %q", got)
	}
	wantSockets := []Socket{
		{"tcp", "0.0.0.0", 22, "sshd", "", "ssh.service"},
		{"tcp", "0.0.0.0", 80, "nginx", "", "nginx.service"},
		{"tcp6", "::", 80, "nginx", "", "nginx.service"},
		{"tcp", "127.0.0.1", 631, "cupsd", "", ""},
		{"tcp", "0.0.0.0", 2525, "mariadbd", "", "mariadb.service"},
		{"tcp", "127.0.0.1", 7000, "lookalike", "", ""},
		{"tcp", "0.0.0.0", 8080, "docker-proxy", "web", ""},
		{"tcp6", "::", 8080, "docker-proxy", "web", ""},
		{"tcp", "192.0.2.10", 9000, "hostapp", "hostnet", ""},
		{"tcp", "192.0.2.10", 9001, "hostapp", "hostnet", ""},
		{"tcp", "0.0.0.0", 9100, "node_exporter", "", ""},
	}
	if !reflect.DeepEqual(inv.Sockets, wantSockets) {
		t.Errorf("sockets =\n%+v\nwant\n%+v", inv.Sockets, wantSockets)
	}
	if h.cgroupRead[500] != 1 || h.cgroupRead[100] != 0 || h.cgroupRead[4100] != 1 || h.cgroupRead[4200] != 1 {
		t.Errorf("cgroup reads = %v, want one per process and running container, none for docker-proxy", h.cgroupRead)
	}
	wantMarkers := map[string]bool{"nginx": true, "redis": false, "pkgonly": false}
	if !reflect.DeepEqual(inv.Markers, wantMarkers) {
		t.Errorf("markers = %v, want %v", inv.Markers, wantMarkers)
	}
	if got := h.called("dpkg-query"); !reflect.DeepEqual(got, [][]string{{"--show",
		`--showformat=${Package}\t${db:Status-Abbrev}\n`, "--", "foo", "nginx", "redis-server"}}) {
		t.Errorf("dpkg-query calls = %q", got)
	}
	wantPorts := []Port{{80, "tcp", "http"}, {8080, "tcp", "http"}}
	if !reflect.DeepEqual(inv.Ports, wantPorts) {
		t.Errorf("ports = %+v, want %+v", inv.Ports, wantPorts)
	}
	// Never 22, 9100 or a port of mariadbd, never one on loopback alone; 9000 refused is left out.
	slices.Sort(h.recognized)
	if !reflect.DeepEqual(h.recognized, []uint16{80, 8080, 9000, 9001}) {
		t.Errorf("recognized ports %v, want 80, 8080, 9000 and 9001", h.recognized)
	}
}

func TestAContainerWhoseCgroupCannotBeReadRunsNoSocket(t *testing.T) {
	h := wholeHost(t)
	delete(h.cgroups, 4200)

	inv := Run(context.Background(), nil)

	for _, s := range inv.Sockets {
		if s.Container == "hostnet" {
			t.Errorf("socket %+v is the container's, whose cgroup cannot be read", s)
		}
	}
}

func TestTextsTheContractCannotCarryAreLeftEmpty(t *testing.T) {
	h := stubHost(t)
	long := strings.Repeat("x", 100_000)
	h.answer("systemctl", strings.Repeat("u", 256)+".service loaded active running too long\n"+
		"ok.service loaded "+strings.Repeat("a", 65)+" running x\n"+
		"ok2.service loaded active r\x01un x\n", nil)
	h.tools["docker"] = func(args []string) ([]byte, error) {
		if args[0] == "ps" {
			return []byte(idWeb + "\n" + idHost + "\n"), nil
		}
		return json.Marshal([]map[string]any{
			{"Id": strings.Repeat("d", 129), "Name": "/web",
				"Config": map[string]any{"Image": strings.Repeat("i", 513),
					"Labels": map[string]string{"com.docker.compose.project": "a\x7fb",
						"com.docker.compose.service": strings.Repeat("s", 255)}},
				"State": map[string]any{"Status": "running", "Health": map[string]string{"Status": "a\nb"}},
				"Mounts": []map[string]string{{"Destination": "/" + strings.Repeat("m", 1024)},
					{"Destination": "/ok"}, {"Destination": "/bad\tpath"}}},
			{"Id": idHost, "Name": "/" + strings.Repeat("n", 256)},
		})
	}
	h.listeners = []probe.Listener{listener("127.0.0.1", 1000, 10), listener("127.0.0.1", 1001, 11),
		listener("127.0.0.1", 1002, 12)}
	h.processes = map[int32]string{10: long, 11: "evil\nname", 12: strings.Repeat("ä", 255)}

	inv := Run(context.Background(), nil)

	wantUnits := []Unit{{"ok.service", "", "running"}, {"ok2.service", "active", ""}}
	if !reflect.DeepEqual(inv.Units, wantUnits) {
		t.Errorf("units = %+v, want %+v", inv.Units, wantUnits)
	}
	wantContainers := []Container{{Name: "web", ComposeService: strings.Repeat("s", 255), State: "running",
		Ports: []ContainerPort{}, Mounts: []string{"/ok"}}}
	if !reflect.DeepEqual(inv.Containers, wantContainers) {
		t.Errorf("containers = %+v, want %+v", inv.Containers, wantContainers)
	}
	wantSockets := []Socket{{"tcp", "127.0.0.1", 1000, "", "", ""}, {"tcp", "127.0.0.1", 1001, "", "", ""},
		{"tcp", "127.0.0.1", 1002, strings.Repeat("ä", 255), "", ""}}
	if !reflect.DeepEqual(inv.Sockets, wantSockets) {
		t.Errorf("sockets = %+v, want the names too long or with a control character empty", inv.Sockets)
	}
}

// keys returns the keys of the JSON object data.
func keys(t *testing.T, data []byte) []string {
	t.Helper()
	var m map[string]json.RawMessage
	if err := json.Unmarshal(data, &m); err != nil {
		t.Fatal(err)
	}
	var k []string
	for key := range m {
		k = append(k, key)
	}
	slices.Sort(k)
	return k
}

func TestTheInventoryHasTheContractsShape(t *testing.T) {
	wholeHost(t)
	data, err := json.Marshal(Run(context.Background(), wholeMarkers))
	if err != nil {
		t.Fatal(err)
	}
	var inv struct {
		Units, Sockets, Containers, Ports, Vhosts []json.RawMessage
	}
	if err := json.Unmarshal(data, &inv); err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct {
		name string
		got  []string
		want string
	}{
		{"inventory", keys(t, data), "complete containers duration_ms markers partial ports shares sockets ts units vhosts"},
		{"unit", keys(t, inv.Units[0]), "name state sub"},
		{"socket", keys(t, inv.Sockets[0]), "addr container port process proto unit"},
		{"container", keys(t, inv.Containers[2]), "compose_project compose_service health id image listening mounts name ports state"},
		{"port", keys(t, inv.Ports[0]), "port proto protocol"},
		{"vhost", keys(t, inv.Vhosts[0]), "app name port server tls"},
	} {
		if strings.Join(c.got, " ") != c.want {
			t.Errorf("%s keys = %v, want %s", c.name, c.got, c.want)
		}
	}
	if !strings.Contains(string(inv.Containers[2]), `{"private":443,"public":null,"proto":"tcp"}`) {
		t.Errorf("container = %s, want an unpublished port with public null", inv.Containers[2])
	}
	if strings.Contains(string(data), "SECRET") || strings.Contains(string(data), "daemon off") ||
		strings.Contains(string(data), `"other"`) {
		t.Errorf("inventory = %s, want no environment, command or other label", data)
	}
}

func TestADiscoveryOfANearlyEmptyHostIsWhole(t *testing.T) {
	h := stubHost(t)
	delete(h.paths, systemdDir)

	inv := Run(context.Background(), nil)

	data, _ := json.Marshal(inv)
	for _, want := range []string{`"partial":false`, `"units":[]`, `"sockets":[]`, `"containers":[]`, `"markers":{}`, `"ports":[]`} {
		if !strings.Contains(string(data), want) {
			t.Errorf("inventory = %s, want %s", data, want)
		}
	}
	// Without systemd no systemctl; docker is not installed.
	if got := h.called("systemctl"); got != nil {
		t.Errorf("systemctl calls without systemd = %q, want none", got)
	}
	if got := h.called("docker"); len(got) != 1 {
		t.Errorf("docker calls = %q, want the one that finds it missing", got)
	}
}

func TestADiscoveryOnWindowsReadsTheServicesAndSockets(t *testing.T) {
	h := wholeHost(t)
	linuxHost, markerHost, windowsHost = false, false, true
	services := []Unit{{Name: "NTDS", State: "active", Sub: "running"}, {Name: "Spooler", State: "inactive", Sub: "stopped"}}
	listServices = func() ([]Unit, error) { return services, nil }

	inv := Run(context.Background(), wholeMarkers)

	if inv.Partial || !reflect.DeepEqual(inv.Units, services) || len(inv.Containers) != 0 || len(inv.Markers) != 0 {
		t.Errorf("inventory = %+v, want the services as units, sockets and ports, whole", inv)
	}
	if len(inv.Sockets) == 0 || len(inv.Ports) != 2 {
		t.Errorf("sockets %d, ports %+v: want them read", len(inv.Sockets), inv.Ports)
	}
	if len(h.calls) != 0 {
		t.Errorf("tool calls %q off Linux, want none", h.calls)
	}
}

func TestAServiceTheContractCannotCarryIsLeftOut(t *testing.T) {
	stubHost(t)
	windowsHost = true
	listServices = func() ([]Unit, error) {
		return []Unit{
			{Name: "W3SVC", State: "active", Sub: "running"},
			{Name: "bad\x01name", State: "active", Sub: "running"},
			{Name: strings.Repeat("s", maxNameLen+1), State: "active", Sub: "running"},
		}, nil
	}

	units, ok := collectUnits(context.Background())

	if want := []Unit{{Name: "W3SVC", State: "active", Sub: "running"}}; !ok || !reflect.DeepEqual(units, want) {
		t.Errorf("collectUnits = %+v, whole %v; want %+v, whole", units, ok, want)
	}
}

func TestServicesBeyondTheCapOrAFailedListMakeTheUnitsPartial(t *testing.T) {
	stubHost(t)
	windowsHost = true
	many := make([]Unit, maxUnits+1)
	for i := range many {
		many[i] = Unit{Name: fmt.Sprintf("svc%d", i), State: "active", Sub: "running"}
	}
	listServices = func() ([]Unit, error) { return many, nil }
	if units, ok := collectUnits(context.Background()); ok || len(units) != maxUnits {
		t.Errorf("over the cap: %d units, whole %v; want %d, partial", len(units), ok, maxUnits)
	}
	listServices = func() ([]Unit, error) { return nil, errors.New("access denied") }
	if units, ok := collectUnits(context.Background()); ok || units == nil || len(units) != 0 {
		t.Errorf("failed list: %+v, whole %v; want an empty list, partial", units, ok)
	}
}

// FreeBSD (R-1248): no systemd units and no docker, but the markers count, by their paths; dpkg and
// rpm are not installed there, so a marker of packages alone is not installed.
func TestADiscoveryOnFreeBSDChecksTheMarkersByTheirPaths(t *testing.T) {
	h := wholeHost(t)
	linuxHost, freebsdHost = false, true
	listRCUnits = func(context.Context) ([]probe.RCUnit, bool, error) { return []probe.RCUnit{}, true, nil }
	delete(h.tools, "dpkg-query")
	h.paths["/usr/local/opnsense/version/core"] = true
	markers := append(slices.Clone(wholeMarkers),
		probe.Marker{ID: "opnsense.core", Paths: []string{"/usr/local/opnsense/version/core"}})

	inv := Run(context.Background(), markers)

	want := map[string]bool{"nginx": true, "redis": false, "pkgonly": false, "opnsense.core": true}
	if inv.Partial || !reflect.DeepEqual(inv.Markers, want) {
		t.Errorf("partial %v, markers %v: want %v, whole", inv.Partial, inv.Markers, want)
	}
	if len(inv.Units) != 0 || len(inv.Containers) != 0 || len(inv.Sockets) == 0 || len(inv.Ports) != 2 {
		t.Errorf("inventory = %+v, want no units and containers, the sockets and ports read", inv)
	}
	if got := append(h.called("systemctl"), h.called("docker")...); got != nil {
		t.Errorf("systemctl and docker calls %q on FreeBSD, want none", got)
	}
}

// R-1448: on FreeBSD the units are the enabled rc.d scripts by their bare name, the name the unit
// sensor asks service(8) by and the catalog matches like a Windows service.
func TestADiscoveryOnFreeBSDReadsTheRCScriptsAsUnits(t *testing.T) {
	stubHost(t)
	linuxHost, freebsdHost = false, true
	listRCUnits = func(context.Context) ([]probe.RCUnit, bool, error) {
		return []probe.RCUnit{{Name: "haproxy", Running: true}, {Name: "php_fpm"}, {Name: "bad\x01name", Running: true}}, true, nil
	}

	units, whole := collectUnits(context.Background())

	want := []Unit{{Name: "haproxy", State: "active", Sub: "running"}, {Name: "php_fpm", State: "inactive", Sub: "stopped"}}
	if !whole || !reflect.DeepEqual(units, want) {
		t.Errorf("collectUnits = %+v, whole %v; want %+v, whole", units, whole, want)
	}
}

func TestRCScriptsCutShortOrNotListedMakeTheUnitsPartial(t *testing.T) {
	stubHost(t)
	linuxHost, freebsdHost = false, true
	listRCUnits = func(context.Context) ([]probe.RCUnit, bool, error) {
		return []probe.RCUnit{{Name: "haproxy", Running: true}}, false, nil
	}
	if units, whole := collectUnits(context.Background()); whole || len(units) != 1 {
		t.Errorf("a status call that did not answer: %+v, whole %v; want the scripts asked so far, partial", units, whole)
	}
	listRCUnits = func(context.Context) ([]probe.RCUnit, bool, error) {
		return nil, false, errors.New("service -e: exit status 1")
	}
	if units, whole := collectUnits(context.Background()); whole || units == nil || len(units) != 0 {
		t.Errorf("a failed service -e: %+v, whole %v; want an empty list, partial", units, whole)
	}
	many := make([]probe.RCUnit, maxUnits+1)
	for i := range many {
		many[i] = probe.RCUnit{Name: fmt.Sprintf("rc%d", i)}
	}
	listRCUnits = func(context.Context) ([]probe.RCUnit, bool, error) { return many, true, nil }
	if units, whole := collectUnits(context.Background()); whole || len(units) != maxUnits {
		t.Errorf("over the cap: %d units, whole %v; want %d, partial", len(units), whole, maxUnits)
	}
}

func TestAPartTheDiscoveryCouldNotReadMakesItPartial(t *testing.T) {
	cases := []struct {
		name       string
		incomplete []string
		spoil      func(t *testing.T, h *fakeHost)
		check      func(t *testing.T, inv Inventory)
	}{
		{"systemctl fails", []string{"units"}, func(_ *testing.T, h *fakeHost) {
			h.answer("systemctl", "", errors.New("Failed to connect to bus"))
		}, func(t *testing.T, inv Inventory) {
			if len(inv.Units) != 0 {
				t.Errorf("units = %+v, want none", inv.Units)
			}
		}},
		{"docker daemon down", []string{"containers"}, func(t *testing.T, h *fakeHost) {
			h.answer("docker", "", exitError(t, 1))
		}, func(t *testing.T, inv Inventory) {
			if len(inv.Containers) != 0 {
				t.Errorf("containers = %+v, want none", inv.Containers)
			}
		}},
		{"a container went away before inspect", []string{"containers"}, func(t *testing.T, h *fakeHost) {
			gone := exitError(t, 1)
			h.tools["docker"] = func(args []string) ([]byte, error) {
				if args[0] == "ps" {
					return []byte(idWeb + "\n" + idOld + "\n"), nil
				}
				return []byte(`[{"Id": "` + idWeb + `", "Name": "/web", "State": {"Status": "running"}}]`), gone
			}
		}, func(t *testing.T, inv Inventory) {
			if len(inv.Containers) != 1 || inv.Containers[0].Name != "web" {
				t.Errorf("containers = %+v, want the one inspect still printed", inv.Containers)
			}
		}},
		{"inspect answers no JSON", []string{"containers"}, func(_ *testing.T, h *fakeHost) {
			h.tools["docker"] = func(args []string) ([]byte, error) {
				if args[0] == "ps" {
					return []byte(idWeb + "\n"), nil
				}
				return []byte("Error response from daemon"), nil
			}
		}, func(t *testing.T, inv Inventory) {
			if len(inv.Containers) != 0 {
				t.Errorf("containers = %+v, want none", inv.Containers)
			}
		}},
		{"the listeners cannot be read", []string{"sockets", "ports"}, func(_ *testing.T, h *fakeHost) {
			h.listenErr = errors.New("permission denied")
		}, func(t *testing.T, inv Inventory) {
			if len(inv.Sockets) != 0 || len(inv.Ports) != 0 {
				t.Errorf("sockets %+v, ports %+v: want none", inv.Sockets, inv.Ports)
			}
		}},
		{"dpkg-query fails", []string{"markers"}, func(t *testing.T, h *fakeHost) {
			h.answer("dpkg-query", "", exitError(t, 2))
		}, func(t *testing.T, inv Inventory) {
			// nginx is there by its path; the others are undecided.
			if !reflect.DeepEqual(inv.Markers, map[string]bool{"nginx": true}) {
				t.Errorf("markers = %v, want nginx alone", inv.Markers)
			}
		}},
		{"rpm runs out of time", []string{"markers"}, func(_ *testing.T, h *fakeHost) {
			delete(h.tools, "dpkg-query")
			h.answer("rpm", "", context.DeadlineExceeded)
		}, func(t *testing.T, inv Inventory) {
			if !reflect.DeepEqual(inv.Markers, map[string]bool{"nginx": true}) {
				t.Errorf("markers = %v, want nginx alone", inv.Markers)
			}
		}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			h := wholeHost(t)
			c.spoil(t, h)

			inv := Run(context.Background(), wholeMarkers)

			if !inv.Partial {
				t.Error("partial = false, want a discovery that could not read a part partial")
			}
			// Only the spoiled sections are incomplete: the others let their findings go.
			want := wholeSections()
			for _, section := range c.incomplete {
				want[section] = false
			}
			if !reflect.DeepEqual(inv.Complete, want) {
				t.Errorf("complete = %v, want %v", inv.Complete, want)
			}
			c.check(t, inv)
		})
	}
}

func TestRpmTellsTheInstalledPackages(t *testing.T) {
	h := wholeHost(t)
	delete(h.tools, "dpkg-query")
	notAll := exitError(t, 1)
	h.answer("rpm", "nginx\npackage foo is not installed\npackage redis-server is not installed\n", notAll)

	inv := Run(context.Background(), wholeMarkers)

	if inv.Partial || !reflect.DeepEqual(inv.Markers, map[string]bool{"nginx": true, "redis": false, "pkgonly": false}) {
		t.Errorf("partial %v, markers %v: want nginx alone installed, whole", inv.Partial, inv.Markers)
	}
	if got := h.called("rpm"); !reflect.DeepEqual(got, [][]string{{"--query", `--queryformat=%{NAME}\n`, "foo", "nginx", "redis-server"}}) {
		t.Errorf("rpm calls = %q", got)
	}
}

func TestPackagesAreAskedForInBatches(t *testing.T) {
	h := stubHost(t)
	h.tools["dpkg-query"] = func(args []string) ([]byte, error) {
		return []byte(args[3] + "\tii \n"), nil
	}
	names := make([]string, packageBatch+1)
	for i := range names {
		names[i] = "p" + strconv.Itoa(1000+i)
	}

	installed, whole := installedPackages(context.Background(), names)

	calls := h.called("dpkg-query")
	if !whole || len(calls) != 2 || len(calls[0]) != 3+packageBatch || len(calls[1]) != 4 {
		t.Fatalf("whole %v, %d calls: want two batches", whole, len(calls))
	}
	if !installed[names[0]] || !installed[names[packageBatch]] || len(installed) != 2 {
		t.Errorf("installed = %v, want the first of each batch", installed)
	}
}

func TestTheEndOfTheFrameMakesTheDiscoveryPartial(t *testing.T) {
	h := wholeHost(t)
	h.recognize = func(ctx context.Context, _ uint16) (string, error) {
		<-ctx.Done()
		return "", ctx.Err()
	}
	ctx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
	defer cancel()

	began := time.Now()
	inv := Run(ctx, wholeMarkers)

	if !inv.Partial {
		t.Error("partial = false, want a discovery the frame cut short partial")
	}
	// The sections whole before the frame ended stay complete.
	if inv.Complete["ports"] || !inv.Complete["units"] {
		t.Errorf("complete = %v, want the ports incomplete and the units whole", inv.Complete)
	}
	if took := time.Since(began); took > 5*time.Second {
		t.Errorf("Run took %v, want it to end with its frame", took)
	}
	if len(inv.Units) == 0 || len(inv.Ports) != 0 {
		t.Errorf("units %d, ports %+v: want what was read before the end, no port", len(inv.Units), inv.Ports)
	}
}

func TestAPathThatHangsIsLeftBehind(t *testing.T) {
	h := wholeHost(t)
	release := make(chan struct{})
	t.Cleanup(func() { close(release) })
	h.stat = func(p string) (os.FileInfo, error) {
		if p == "/etc/redis" {
			<-release
		}
		if p == systemdDir || p == "/etc/nginx" {
			return nil, nil
		}
		return nil, fs.ErrNotExist
	}
	// The time limit itself is under test: the one marker that hangs uses it up.
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()

	// The path of "after" is looked up after the one that hangs.
	markers, whole := checkMarkers(ctx, append(slices.Clone(wholeMarkers),
		probe.Marker{ID: "after", Paths: []string{"/etc/zzz"}}))

	if whole {
		t.Error("whole = true, want a check left behind to count")
	}
	// Only the marker whose path hangs is undecided.
	if want := map[string]bool{"nginx": true, "pkgonly": false, "after": false}; !reflect.DeepEqual(markers, want) {
		t.Errorf("markers = %v, want %v", markers, want)
	}
}

func TestAPrivateTreeThatHangsCostsNoMarker(t *testing.T) {
	// R-2485: /home on a server that went away.
	h := stubHost(t)
	h.paths = map[string]bool{"/etc/plain": true, "/var/roothome/.bashrc": true}
	oldTimeout := treeTimeout
	t.Cleanup(func() { treeTimeout = oldTimeout })
	// The time limit itself is under test; every answer but /home's comes long before it.
	treeTimeout = 2 * time.Second
	release := make(chan struct{})
	t.Cleanup(func() { close(release) })
	resolvePath = func(p string) (string, error) {
		switch p {
		case "/home":
			<-release
		case "/root":
			return "/var/roothome", nil
		}
		return p, nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	present, late := presentPaths(ctx, []string{"/etc/gone", "/etc/plain", "/var/roothome/.bashrc"})
	// The tree that answered still hides what lies below its target.
	if len(late) != 0 || !reflect.DeepEqual(present, map[string]bool{"/etc/plain": true}) || ctx.Err() != nil {
		t.Errorf("present = %v, late %v, ctx %v; want /etc/plain, nothing late", present, late, ctx.Err())
	}
}

func TestAPathIsUndecidedWhileAPrivateTreeIsOpen(t *testing.T) {
	// R-2485: /home leads to /srv/home, but its answer never comes.
	for _, tc := range []struct {
		name string
		// The path answers once the trees were given up, or at once with ctx ending first.
		afterTrees bool
		exists     bool
	}{
		{"the path answers after the trees were given up", true, true},
		{"a missing path answers after the trees were given up", true, false},
		{"ctx ends before the trees", false, true},
		{"ctx ends before the trees, the path is missing", false, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			h := stubHost(t)
			h.paths = map[string]bool{"/srv/home/x": tc.exists}
			oldTimeout := treeTimeout
			t.Cleanup(func() { treeTimeout = oldTimeout })
			treeTimeout = time.Hour
			limit := 200 * time.Millisecond
			if tc.afterTrees {
				treeTimeout, limit = 0, 30*time.Second
			}
			release := make(chan struct{})
			t.Cleanup(func() { close(release) })
			resolvePath = func(p string) (string, error) {
				switch {
				case p == "/home":
					<-release
				case p == "/srv/home/x" && tc.afterTrees:
					// presentPaths gives no signal when it gives up the trees; with
					// treeTimeout = 0 it does so long before this answer.
					time.Sleep(time.Second)
				}
				return p, nil
			}
			ctx, cancel := context.WithTimeout(context.Background(), limit)
			defer cancel()
			present, late := presentPaths(ctx, []string{"/srv/home/x"})
			if len(present) != 0 || !late["/srv/home/x"] {
				t.Errorf("present = %v, late = %v; want the path late", present, late)
			}
		})
	}
}

func TestOnlyValidMarkersAreChecked(t *testing.T) {
	long := "/" + strings.Repeat("x", maxPathLen)
	many := func(f func(i int) string) []string {
		s := make([]string, 17)
		for i := range s {
			s[i] = f(i)
		}
		return s
	}
	markers := []probe.Marker{
		{ID: "ok", Paths: []string{"/etc/ok"}, Packages: []string{"ok-pkg", "libstdc++6", "python3.13"}},
		{ID: "ok", Paths: []string{"/etc/second"}},
		{ID: "Upper", Paths: []string{"/etc/x"}},
		{ID: "-dash", Paths: []string{"/etc/x"}},
		{ID: "relative", Paths: []string{"etc/x"}},
		{ID: "unclean", Paths: []string{"/etc/../x"}},
		{ID: "trailing", Paths: []string{"/etc/x/"}},
		{ID: "nul", Paths: []string{"/etc/x\x00"}},
		{ID: "backslash", Paths: []string{`/etc\x`}},
		{ID: "colon", Paths: []string{"/etc/c:x"}},
		{ID: "long", Paths: []string{long}},
		{ID: "paths", Paths: many(func(i int) string { return "/p" + strconv.Itoa(i) })},
		{ID: "option", Packages: []string{"-x"}},
		{ID: "pkgupper", Packages: []string{"Foo"}},
		{ID: "pkgs", Packages: many(func(i int) string { return "p" + strconv.Itoa(i) })},
		{ID: "last", Paths: []string{"/"}},
	}

	valid := validMarkers(markers)

	var ids []string
	for _, m := range valid {
		ids = append(ids, m.ID)
	}
	if !reflect.DeepEqual(ids, []string{"ok", "last"}) || valid[0].Paths[0] != "/etc/ok" {
		t.Errorf("valid markers = %+v, want the first ok and last", valid)
	}
	if !cleanPath("/" + strings.Repeat("x", maxPathLen-1)) {
		t.Error("a path of maxPathLen is refused, want it checked")
	}
}

func TestTheListsAreCutAtTheContractsCaps(t *testing.T) {
	t.Run("units", func(t *testing.T) {
		h := stubHost(t)
		var b strings.Builder
		for i := range maxUnits + 1 {
			b.WriteString("u" + strconv.Itoa(i) + ".service loaded active running x\n")
		}
		h.answer("systemctl", b.String(), nil)
		inv := Run(context.Background(), nil)
		if !inv.Partial || len(inv.Units) != maxUnits {
			t.Errorf("partial %v, %d units: want %d, partial", inv.Partial, len(inv.Units), maxUnits)
		}
		if inv.Complete["units"] || !inv.Complete["containers"] {
			t.Errorf("complete = %v, want the units alone incomplete", inv.Complete)
		}
	})
	t.Run("containers", func(t *testing.T) {
		h := stubHost(t)
		h.tools["docker"] = func(args []string) ([]byte, error) {
			if args[0] == "ps" {
				var ids []string
				for i := range maxContainers + 1 {
					ids = append(ids, fmt.Sprintf("%064x", i))
				}
				return []byte(strings.Join(ids, "\n")), nil
			}
			var out []string
			for _, id := range args[3:] {
				out = append(out, `{"Id": "`+id+`", "Name": "/c`+id+`"}`)
			}
			return []byte("[" + strings.Join(out, ",") + "]"), nil
		}
		inv := Run(context.Background(), nil)
		if inspect := h.called("docker")[1]; len(inspect) != 3+maxContainers {
			t.Errorf("inspect asked for %d containers, want %d", len(inspect)-3, maxContainers)
		}
		if !inv.Partial || len(inv.Containers) != maxContainers {
			t.Errorf("partial %v, %d containers: want %d, partial", inv.Partial, len(inv.Containers), maxContainers)
		}
	})
	t.Run("sockets", func(t *testing.T) {
		h := stubHost(t)
		for i := range maxSockets + 1 {
			h.listeners = append(h.listeners, listener("127.0.0.1", uint16(10000+i), 0))
		}
		inv := Run(context.Background(), nil)
		if !inv.Partial || len(inv.Sockets) != maxSockets || inv.Sockets[maxSockets-1].Port != 10000+maxSockets-1 {
			t.Errorf("partial %v, %d sockets: want the first %d, partial", inv.Partial, len(inv.Sockets), maxSockets)
		}
	})
	t.Run("container ports and mounts", func(t *testing.T) {
		var c inspected
		c.NetworkSettings.Ports = map[string][]portBinding{}
		for i := range maxContainerPorts + 1 {
			c.NetworkSettings.Ports[strconv.Itoa(1000+i)+"/tcp"] = nil
		}
		for i := range maxMounts + 1 {
			c.Mounts = append(c.Mounts, struct{ Destination string }{"/m" + strconv.Itoa(100+i)})
		}
		got := toContainer(c)
		if len(got.Ports) != maxContainerPorts || got.Ports[0].Private != 1000 || len(got.Mounts) != maxMounts || got.Mounts[0] != "/m100" {
			t.Errorf("%d ports, %d mounts: want %d and %d, the first kept", len(got.Ports), len(got.Mounts), maxContainerPorts, maxMounts)
		}
	})
}

func TestContainerPortsSkipWhatIsNoPort(t *testing.T) {
	got := containerPorts(map[string][]portBinding{
		"x/tcp":     nil,
		"0/tcp":     nil,
		"70000/tcp": nil,
		"8080":      nil,
		"5000/tcp":  {{HostPort: ""}, {HostPort: "abc"}},
	})
	want := []ContainerPort{{5000, nil, "tcp"}}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("ports = %+v, want %+v", got, want)
	}
}

// TestDockerProxyIsMatchedByAddressAndPort: two containers publish the same host port on different
// host addresses; each docker-proxy belongs to the container whose binding it listens on, a binding
// without a host address counts for 0.0.0.0 and ::, and one no binding names to none.
func TestDockerProxyIsMatchedByAddressAndPort(t *testing.T) {
	h := stubHost(t)
	var raw []inspected
	if err := json.Unmarshal([]byte(`[
 {"Id": "`+idWeb+`", "Name": "/a", "State": {"Status": "running"},
  "NetworkSettings": {"Ports": {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}]}}},
 {"Id": "`+idHost+`", "Name": "/b", "State": {"Status": "running"},
  "NetworkSettings": {"Ports": {"80/tcp": [{"HostIp": "192.0.2.10", "HostPort": "8080"}],
   "53/udp": [{"HostIp": "", "HostPort": "9053"}]}}},
 {"Id": "`+idOld+`", "Name": "/c", "State": {"Status": "running"},
  "NetworkSettings": {"Ports": {"443/tcp": [{"HostIp": "", "HostPort": "8443"}]}}}
]`), &raw); err != nil {
		t.Fatal(err)
	}
	var containers []Container
	for _, c := range raw {
		containers = append(containers, toContainer(c))
	}
	h.listeners = []probe.Listener{
		listener("127.0.0.1", 8080, 100), listener("192.0.2.10", 8080, 101),
		listener("0.0.0.0", 8443, 102), listener("::", 8443, 103),
		listener("::ffff:127.0.0.1", 8080, 104), listener("0.0.0.0", 8080, 105), listener("0.0.0.0", 9053, 106),
	}
	h.processes = map[int32]string{100: "docker-proxy", 101: "docker-proxy", 102: "docker-proxy",
		103: "docker-proxy", 104: "docker-proxy", 105: "docker-proxy", 106: "docker-proxy"}

	got, ok := collectSockets(context.Background(), containers)

	want := []Socket{
		{"tcp", "127.0.0.1", 8080, "docker-proxy", "a", ""},
		{"tcp", "192.0.2.10", 8080, "docker-proxy", "b", ""},
		{"tcp", "0.0.0.0", 8443, "docker-proxy", "c", ""},
		{"tcp6", "::", 8443, "docker-proxy", "c", ""},
		{"tcp6", "::ffff:127.0.0.1", 8080, "docker-proxy", "a", ""},
		{"tcp", "0.0.0.0", 8080, "docker-proxy", "", ""},
		{"tcp", "0.0.0.0", 9053, "docker-proxy", "", ""},
	}
	slices.SortFunc(got, func(a, b Socket) int { return cmp.Or(cmp.Compare(a.Port, b.Port), strings.Compare(a.Addr, b.Addr)) })
	slices.SortFunc(want, func(a, b Socket) int { return cmp.Or(cmp.Compare(a.Port, b.Port), strings.Compare(a.Addr, b.Addr)) })
	if !ok || !reflect.DeepEqual(got, want) {
		t.Errorf("sockets (ok %v) =\n%+v\nwant\n%+v", ok, got, want)
	}
}

func TestAPartItsTimeCutShortMakesTheDiscoveryPartial(t *testing.T) {
	wholeHost(t)
	old := partTimeout
	partTimeout = 100 * time.Millisecond
	t.Cleanup(func() { partTimeout = old })
	// The processes cannot be read before the part's time is over: the sockets come back without them.
	processName = func(ctx context.Context, _ int32) string {
		<-ctx.Done()
		return ""
	}

	inv := Run(context.Background(), wholeMarkers)

	if !inv.Partial {
		t.Error("partial = false, want a part its time cut short partial")
	}
	if len(inv.Sockets) == 0 || slices.ContainsFunc(inv.Sockets, func(s Socket) bool { return s.Process != "" }) {
		t.Errorf("sockets = %+v, want them without their processes", inv.Sockets)
	}
	// The parts after it run in a time of their own.
	if len(inv.Markers) != len(wholeMarkers) {
		t.Errorf("markers = %v, want all of them decided", inv.Markers)
	}
}

func TestThePortsAreCutAtTheContractsCap(t *testing.T) {
	h := stubHost(t)
	sockets := make([]Socket, maxPorts+1)
	for i := range sockets {
		sockets[i] = Socket{Proto: "tcp", Addr: "0.0.0.0", Port: uint16(10000 + i), Process: "app"}
		h.protocols[sockets[i].Port] = "http"
	}

	ports, whole := recognizePorts(context.Background(), sockets)

	if whole || len(ports) != maxPorts || len(h.recognized) != maxPorts {
		t.Errorf("whole %v, %d ports of %d recognized: want the first %d, partial", whole, len(ports), len(h.recognized), maxPorts)
	}
	if ports[maxPorts-1].Port != uint16(10000+maxPorts-1) {
		t.Errorf("last port = %d, want the lowest ports kept", ports[maxPorts-1].Port)
	}
}

func TestTheListeningPortsAreAskedOnlyOfARunningContainerOnItsOwnNetwork(t *testing.T) {
	h := stubHost(t)
	h.listening = map[int32][]uint16{10: {8000}, 11: {1}, 12: {2}, 13: {3}, 15: {}}
	many := make([]uint16, maxContainerPorts+5)
	for i := range many {
		many[i] = uint16(1000 + i)
	}
	h.listening[16] = many
	h.listening[17] = many[:maxContainerPorts]
	var raw []inspected
	if err := json.Unmarshal([]byte(`[
 {"Name": "/own", "State": {"Status": "running", "Pid": 10}, "HostConfig": {"NetworkMode": "bridge"}},
 {"Name": "/host", "State": {"Status": "running", "Pid": 11}, "HostConfig": {"NetworkMode": "host"}},
 {"Name": "/none", "State": {"Status": "running", "Pid": 12}, "HostConfig": {"NetworkMode": "none"}},
 {"Name": "/joined", "State": {"Status": "running", "Pid": 13}, "HostConfig": {"NetworkMode": "container:own"}},
 {"Name": "/gone", "State": {"Status": "running", "Pid": 14}, "HostConfig": {"NetworkMode": "bridge"}},
 {"Name": "/quiet", "State": {"Status": "running", "Pid": 15}, "HostConfig": {"NetworkMode": "bridge"}},
 {"Name": "/busy", "State": {"Status": "running", "Pid": 16}, "HostConfig": {"NetworkMode": "bridge"}},
 {"Name": "/full", "State": {"Status": "running", "Pid": 17}, "HostConfig": {"NetworkMode": "bridge"}},
 {"Name": "/stopped", "State": {"Status": "exited", "Pid": 0}, "HostConfig": {"NetworkMode": "bridge"}}
]`), &raw); err != nil {
		t.Fatal(err)
	}
	want := map[string][]uint16{"own": {8000}, "host": nil, "none": nil, "joined": nil,
		// A namespace that cannot be read is not known; one where nothing listens is known empty. More
		// ports than the contract carries are not known either: a cut list would pass for the whole.
		"gone": nil, "quiet": {}, "busy": nil,
		"full": many[:maxContainerPorts], "stopped": nil}
	for _, c := range raw {
		name := strings.TrimPrefix(c.Name, "/")
		got := listeningIn(c)
		if !reflect.DeepEqual(got, want[name]) || (got == nil) != (want[name] == nil) {
			t.Errorf("%s: listening = %#v, want %#v", name, got, want[name])
		}
	}
}

func TestAUnitTheContractCannotCarryIsLeftEmpty(t *testing.T) {
	h := stubHost(t)
	h.listeners = []probe.Listener{listener("0.0.0.0", 3000, 7), listener("0.0.0.0", 3001, 8)}
	h.processes = map[int32]string{7: "gitea", 8: "app"}
	h.cgroups = map[int32]probe.Cgroups{7: {"0:": "/system.slice/gitea.service"},
		8: {"0:": "/system.slice/" + strings.Repeat("u", 256) + ".service"}}

	got, ok := collectSockets(context.Background(), nil)

	want := []Socket{{"tcp", "0.0.0.0", 3000, "gitea", "", "gitea.service"}, {"tcp", "0.0.0.0", 3001, "app", "", ""}}
	if !ok || !reflect.DeepEqual(got, want) {
		t.Errorf("sockets = %+v, %v, want %+v: a unit too long is left empty", got, ok, want)
	}
}

func TestTheVhostsGoIntoTheInventoryWithoutPathsAndCut(t *testing.T) {
	h := stubHost(t)
	for i := range maxVhosts + 1 {
		h.vhosts = append(h.vhosts, probe.Vhost{Server: "nginx", Name: fmt.Sprintf("h%d.example.org", i), Port: 443, TLS: true})
	}
	inv := Run(context.Background(), nil)
	if len(inv.Vhosts) != maxVhosts || !inv.Partial {
		t.Errorf("vhosts = %d, partial %v; want %d and partial", len(inv.Vhosts), inv.Partial, maxVhosts)
	}

	h.vhosts = h.vhosts[:2]
	inv = Run(context.Background(), nil)
	if len(inv.Vhosts) != 2 || inv.Vhosts[1] != (Vhost{Server: "nginx", Name: "h1.example.org", Port: 443, TLS: true}) {
		t.Errorf("vhosts = %+v", inv.Vhosts)
	}
}

func TestANginxThatDoesNotLoadMakesTheDiscoveryPartial(t *testing.T) {
	h := stubHost(t)
	h.vhosts = []probe.Vhost{{Server: "nginx", Name: "a.example.org", Port: 80}}
	h.vhostErr = errors.New("nginx -T fails")
	inv := Run(context.Background(), nil)
	if !inv.Partial || len(inv.Vhosts) != 1 {
		t.Errorf("partial %v, vhosts %+v; want partial with the vhost read", inv.Partial, inv.Vhosts)
	}
}

func TestNoVhostsAreReadOffLinux(t *testing.T) {
	h := stubHost(t)
	linuxHost, markerHost = false, false
	h.vhosts = []probe.Vhost{{Server: "nginx", Name: "a.example.org", Port: 80}}
	inv := Run(context.Background(), nil)
	if inv.Vhosts == nil || len(inv.Vhosts) != 0 {
		t.Errorf("vhosts = %#v, want an empty list", inv.Vhosts)
	}
}

func TestSharesGoIntoTheInventoryAsMountPointAndType(t *testing.T) {
	h := stubHost(t)
	h.shares = []probe.NetMount{{Mountpoint: "/mnt/pve/backup", FSType: "nfs4"}, {Mountpoint: "/srv/team", FSType: "cifs"}}
	inv := Run(context.Background(), nil)
	want := []Share{{"/mnt/pve/backup", "nfs4"}, {"/srv/team", "cifs"}}
	if !reflect.DeepEqual(inv.Shares, want) || !inv.Complete["shares"] {
		t.Errorf("shares = %+v, complete %v; want %+v and whole", inv.Shares, inv.Complete["shares"], want)
	}
	data, err := json.Marshal(inv.Shares[0])
	if err != nil || string(data) != `{"mountpoint":"/mnt/pve/backup","fstype":"nfs4"}` {
		t.Errorf("share JSON = %s, %v", data, err)
	}
}

func TestSharesCutOrUnreadMakeTheirSectionPartialAlone(t *testing.T) {
	h := stubHost(t)
	for i := range maxShares + 1 {
		h.shares = append(h.shares, probe.NetMount{Mountpoint: fmt.Sprintf("/mnt/s%d", i), FSType: "nfs"})
	}
	h.shares = append(h.shares, probe.NetMount{Mountpoint: "/" + strings.Repeat("a", maxPathLen), FSType: "nfs"})
	inv := Run(context.Background(), nil)
	if len(inv.Shares) != maxShares || inv.Complete["shares"] || !inv.Partial || !inv.Complete["vhosts"] {
		t.Errorf("shares %d, complete %v; want %d, the shares section alone partial", len(inv.Shares), inv.Complete, maxShares)
	}

	h.shares = []probe.NetMount{{Mountpoint: "/" + strings.Repeat("a", maxPathLen), FSType: "nfs"}}
	inv = Run(context.Background(), nil)
	if len(inv.Shares) != 0 || !inv.Complete["shares"] {
		t.Errorf("shares %+v, complete %v: a mount point too long is left out, the list stays whole", inv.Shares, inv.Complete["shares"])
	}

	h.shares, h.shareErr = nil, errors.New("no mountinfo")
	inv = Run(context.Background(), nil)
	if inv.Shares == nil || len(inv.Shares) != 0 || inv.Complete["shares"] {
		t.Errorf("shares %#v, complete %v; want an empty list, partial", inv.Shares, inv.Complete["shares"])
	}
}

func TestNoSharesAreReadOffLinux(t *testing.T) {
	h := stubHost(t)
	linuxHost, markerHost = false, false
	h.shares = []probe.NetMount{{Mountpoint: "/mnt/x", FSType: "nfs"}}
	inv := Run(context.Background(), nil)
	if inv.Shares == nil || len(inv.Shares) != 0 || !inv.Complete["shares"] {
		t.Errorf("shares = %#v, complete %v; want an empty, whole list", inv.Shares, inv.Complete["shares"])
	}
}

func TestCleanPathRefusesThePrivateTrees(t *testing.T) {
	// The agent tells nobody whether a user's or a process's own path exists (R-2157).
	for _, p := range []string{"/home", "/home/alice/.ssh/id_ed25519", "/root/.bash_history", "/tmp/x", "/var/tmp/x",
		"/run/user/1000/bus", "/proc/1/environ", "/proc/4242", "/proc/self/cwd", "/proc/thread-self/fd/0",
		"/dev/shm/sem.x", "/run/media/alice/usb", "/var/lib/lxc/100/rootfs/root/.ssh/id_ed25519",
		"/var/spool/cron/crontabs/alice", "/var/mail/alice", "/var/lib/vz/images/100/subvol-100-disk-0/etc/shadow",
		"/var/lib/machines/c1/root", "/var/lib/containers/storage/overlay", "/var/lib/docker/overlay2/x/merged/root",
		"/var/lib/docker/volumes/v/_data", "/var/lib/incus/containers/c1", "/var/lib/lxd/containers/c1"} {
		if cleanPath(p) {
			t.Errorf("cleanPath(%q) = true, want refused", p)
		}
	}
	// The catalog's markers (apps/monitoring/app/catalog/modules) and their neighbours stay checked.
	for _, p := range []string{"/etc/nginx/nginx.conf", "/proc/mdstat", "/proc/sys/kernel/tainted", "/dev/ipmi0",
		"/dev/ipmi/0", "/sys/class/hwmon", "/homeassistant", "/rooted", "/run/docker.sock", "/proc/1x", "/var/lib/docker",
		"/var/lib/lxcfs"} {
		if !cleanPath(p) {
			t.Errorf("cleanPath(%q) = false, want checked", p)
		}
	}
}

func TestPresentPathsCountsALinkIntoAPrivateTreeAsAbsent(t *testing.T) {
	// A path that only a link turns private, like /var/run/user -> /run/user, answers as a missing
	// path does; one that cannot be resolved too (R-2157).
	h := stubHost(t)
	h.paths = map[string]bool{"/etc/plain": true, "/var/run/user/1000/bus": true, "/etc/unresolvable": true}
	resolvePath = func(p string) (string, error) {
		switch p {
		case "/var/run/user/1000/bus":
			return "/run/user/1000/bus", nil
		case "/etc/unresolvable":
			return "", fs.ErrPermission
		}
		return p, nil
	}
	present, late := presentPaths(context.Background(), []string{"/etc/plain", "/var/run/user/1000/bus", "/etc/unresolvable"})
	if len(late) != 0 || len(present) != 1 || !present["/etc/plain"] {
		t.Errorf("present = %v, late %v; want only /etc/plain", present, late)
	}
}

func TestPresentPathsRefusesTheLinkTargetOfAPrivateTree(t *testing.T) {
	// Where /home or /root is itself a link (FreeBSD /usr/home, ostree /var/home and /var/roothome),
	// the plan may name the target directly: it is as private as the tree (R-2157).
	h := stubHost(t)
	h.paths = map[string]bool{"/etc/plain": true, "/usr/home/alice/.ssh/id_ed25519": true,
		"/var/roothome/.bash_history": true, "/usr/homework": true}
	resolvePath = func(p string) (string, error) {
		switch p {
		case "/home":
			return "/usr/home", nil
		case "/root":
			return "/var/roothome", nil
		}
		return p, nil
	}
	present, late := presentPaths(context.Background(), []string{"/etc/plain", "/usr/home/alice/.ssh/id_ed25519",
		"/var/roothome/.bash_history", "/usr/homework"})
	if len(late) != 0 || len(present) != 2 || !present["/etc/plain"] || !present["/usr/homework"] {
		t.Errorf("present = %v, late %v; want only /etc/plain and /usr/homework", present, late)
	}
}

func TestPresentPathsStatsTheResolvedPath(t *testing.T) {
	// The path checked against the private trees is the one statted, not the link that a local user
	// could turn elsewhere in between (R-2157).
	h := stubHost(t)
	h.paths = map[string]bool{"/srv/real": true}
	resolvePath = func(p string) (string, error) {
		if p == "/srv/link" {
			return "/srv/real", nil
		}
		return p, nil
	}
	present, _ := presentPaths(context.Background(), []string{"/srv/link"})
	if !present["/srv/link"] {
		t.Errorf("present = %v; want /srv/link answered by its target", present)
	}
}

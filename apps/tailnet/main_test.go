package main

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"net/netip"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/coder/websocket"
	"tailscale.com/ipn/ipnstate"
	"tailscale.com/logpolicy"
	"tailscale.com/types/key"
)

func TestLogDirectoryUsesApplicationState(t *testing.T) {
	t.Setenv("TS_LOGS_DIR", "")
	dir := t.TempDir()
	if err := configureLogDirectory(dir); err != nil {
		t.Fatal(err)
	}
	want := filepath.Join(dir, "logs")
	if got := logpolicy.LogsDir(func(string, ...any) {}); got != want {
		t.Errorf("Tailscale log directory = %q, want %q", got, want)
	}
	info, err := os.Stat(want)
	if err != nil {
		t.Fatal(err)
	}
	if info.Mode().Perm() != 0700 {
		t.Errorf("mode = %o, want 700", info.Mode().Perm())
	}
	if err := configureLogDirectory("relative"); err == nil {
		t.Error("relative directory accepted")
	}
}

func TestReceiverIP(t *testing.T) {
	v4 := netip.MustParseAddr("100.100.100.30")
	v6 := netip.MustParseAddr("fd7a:115c:a1e0::30")
	status := &ipnstate.Status{
		CurrentTailnet: &ipnstate.TailnetStatus{MagicDNSSuffix: "example.ts.net"},
		Peer: map[key.NodePublic]*ipnstate.PeerStatus{
			{}: {DNSName: "pi.example.ts.net.", TailscaleIPs: []netip.Addr{v6, v4}, InNetworkMap: true},
		},
	}
	for name, expected := range map[string]netip.Addr{
		"pi": v4, "PI.example.ts.net.": v4, v4.String(): v4, v6.String(): v6,
		"pi.local": {}, "192.168.1.2": {}, "100.100.100.40": {},
	} {
		if got := receiverIP(status, name); got != expected {
			t.Errorf("receiverIP(%q) = %v, want %v", name, got, expected)
		}
	}
	status.CurrentTailnet.MagicDNSSuffix = "guest.ts.net"
	if got := receiverIP(status, "pi.example.ts.net"); got != v4 {
		t.Errorf("shared device lookup = %v, want %v", got, v4)
	}
	if got := receiverIP(status, "pi"); got.IsValid() {
		t.Errorf("foreign device resolved by short name: %v", got)
	}
}

func TestReceiverProxy(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/selection":
			if r.URL.Query().Get("terms") != "синтетична фраза" {
				t.Errorf("query changed: %s", r.URL.RawQuery)
			}
			http.Error(w, "forbidden", http.StatusForbidden)
		case "/clip/42.mp3":
			w.Header().Set("Content-Type", "audio/mpeg")
			io.WriteString(w, "test audio")
		case "/live.mp3":
			w.Header().Set("Content-Type", "audio/mpeg")
			io.WriteString(w, "first frame\n")
			w.(http.Flusher).Flush()
			<-r.Context().Done()
		case "/transmit":
			connection, err := websocket.Accept(w, r, nil)
			if err != nil {
				t.Error(err)
				return
			}
			defer connection.CloseNow()
			kind, data, err := connection.Read(r.Context())
			if err != nil {
				t.Error(err)
				return
			}
			if err := connection.Write(r.Context(), kind, data); err != nil {
				t.Error(err)
			}
		case "/redirect":
			http.Redirect(w, r, "http://example.invalid", http.StatusFound)
		default:
			t.Errorf("unexpected upstream request %s", r.URL.Path)
		}
	}))
	defer upstream.Close()
	target, err := url.Parse(upstream.URL)
	if err != nil {
		t.Fatal(err)
	}
	proxy := httptest.NewServer(receiverProxy(target, http.DefaultTransport, "/test-secret", false))
	defer proxy.Close()
	client := &http.Client{Timeout: 3 * time.Second}
	for path, expected := range map[string]int{
		"/wrong/clip/42.mp3": 404, "/test-secret/selection?terms=" + url.QueryEscape("синтетична фраза"): 403,
		"/test-secret/clip/42.mp3": 200, "/test-secret/redirect": 502,
	} {
		response, err := client.Get(proxy.URL + path)
		if err != nil {
			t.Fatal(err)
		}
		response.Body.Close()
		if response.StatusCode != expected {
			t.Errorf("%s: status = %d, want %d", path, response.StatusCode, expected)
		}
	}

	response, err := client.Get(proxy.URL + "/test-secret/live.mp3")
	if err != nil {
		t.Fatal(err)
	}
	frame := make([]byte, len("first frame\n"))
	_, err = io.ReadFull(response.Body, frame)
	response.Body.Close()
	if err != nil || string(frame) != "first frame\n" {
		t.Fatalf("live frame = %q, error = %v", frame, err)
	}

	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	connection, _, err := websocket.Dial(ctx, "ws"+strings.TrimPrefix(proxy.URL, "http")+"/test-secret/transmit", nil)
	if err != nil {
		t.Fatal(err)
	}
	defer connection.CloseNow()
	if err := connection.Write(ctx, websocket.MessageBinary, []byte{1, 2}); err != nil {
		t.Fatal(err)
	}
	kind, pcm, err := connection.Read(ctx)
	if err != nil || kind != websocket.MessageBinary || string(pcm) != "\x01\x02" {
		t.Fatalf("PTT frame = %v %v, error = %v", kind, pcm, err)
	}
}

func TestReceiverProxyAllowsOnlyActivationPost(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost || r.URL.Path != "/android/activate" ||
			r.Header.Get("Authorization") != "Bearer synthetic" {
			t.Error("unexpected activation request")
		}
		w.WriteHeader(http.StatusNoContent)
	}))
	defer upstream.Close()
	target, err := url.Parse(upstream.URL)
	if err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		active bool
		path   string
		want   int
	}{
		{false, "/secret/android/activate", http.StatusNotFound},
		{true, "/other/android/activate", http.StatusNotFound},
		{true, "/secret/transmit", http.StatusNotFound},
		{true, "/secret/android/activate?other=1", http.StatusNotFound},
		{true, "/secret/android/activate", http.StatusNoContent},
	} {
		req := httptest.NewRequest(http.MethodPost, test.path, nil)
		req.Header.Set("Authorization", "Bearer synthetic")
		res := httptest.NewRecorder()
		receiverProxy(target, http.DefaultTransport, "/secret", test.active).ServeHTTP(res, req)
		if res.Code != test.want {
			t.Errorf("%v %s: got %d, want %d", test.active, test.path, res.Code, test.want)
		}
	}
}

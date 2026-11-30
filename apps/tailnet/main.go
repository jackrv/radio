package main

import "C"

import (
	"context"
	"crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"net/http/httputil"
	"net/netip"
	"net/url"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"time"

	"tailscale.com/client/local"
	"tailscale.com/ipn/ipnstate"
	"tailscale.com/net/tsaddr"
	"tailscale.com/tsnet"
)

type connection struct {
	node      *tsnet.Server
	client    *local.Client
	server    *http.Server
	transport *http.Transport
	gateway   string
	cancel    context.CancelFunc
}

var bridge struct {
	sync.Mutex
	active *connection
}

//export radio345_tailnet_start
func radio345_tailnet_start(directory, receiver *C.char) *C.char {
	return startTailnet(C.GoString(directory), C.GoString(receiver), "")
}

//export radio345_tailnet_start_with_auth
func radio345_tailnet_start_with_auth(directory, receiver, authKey *C.char) *C.char {
	return startTailnet(C.GoString(directory), C.GoString(receiver), C.GoString(authKey))
}

func startTailnet(stateDir, receiver, authKey string) *C.char {
	bridge.Lock()
	defer bridge.Unlock()
	if bridge.active != nil {
		return C.CString(bridge.active.gateway)
	}
	target, err := url.Parse(receiver)
	if err != nil || target.Hostname() == "" || target.Port() == "" || target.User != nil ||
		(target.Scheme != "http" && target.Scheme != "https") {
		return nil
	}
	if err := configureLogDirectory(stateDir); err != nil {
		return nil
	}
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		return nil
	}
	node := &tsnet.Server{
		Dir:        stateDir,
		Hostname:   "radio345-" + runtime.GOOS,
		ControlURL: "https://controlplane.tailscale.com",
		AuthKey:    authKey,
		Logf:       func(string, ...any) {},
		UserLogf:   func(string, ...any) {},
	}
	client, err := node.LocalClient()
	if err != nil {
		node.Close()
		listener.Close()
		return nil
	}

	var secret [32]byte
	rand.Read(secret[:])
	prefix := "/" + hex.EncodeToString(secret[:])
	transport := node.HTTPClient().Transport.(*http.Transport)
	transport.DialContext = func(ctx context.Context, network, address string) (net.Conn, error) {
		ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
		defer cancel()
		host, port, err := net.SplitHostPort(address)
		if err != nil {
			return nil, err
		}
		status, err := client.Status(ctx)
		if err != nil {
			return nil, err
		}
		ip := receiverIP(status, host)
		if !ip.IsValid() {
			return nil, errors.New("receiver is not a Tailscale peer")
		}
		return node.Dial(ctx, network, net.JoinHostPort(ip.String(), port))
	}
	transport.ResponseHeaderTimeout = 12 * time.Second
	ctx, cancel := context.WithCancel(context.Background())
	server := &http.Server{
		Handler:           receiverProxy(target, transport, prefix, authKey != ""),
		ReadHeaderTimeout: 5 * time.Second,
		IdleTimeout:       30 * time.Second,
		BaseContext:       func(net.Listener) context.Context { return ctx },
	}
	gateway := "http://" + listener.Addr().String() + prefix
	bridge.active = &connection{node: node, client: client, server: server, transport: transport, gateway: gateway, cancel: cancel}
	go server.Serve(listener)
	return C.CString(gateway)
}

func configureLogDirectory(stateDir string) error {
	if !filepath.IsAbs(stateDir) {
		return errors.New("Tailscale state directory must be absolute")
	}
	// LocalBackend looks up TS_LOGS_DIR independently of tsnet.Server.Dir.
	// Android apps do not have a writable system cache or default temp directory.
	dir := filepath.Join(stateDir, "logs")
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	return os.Setenv("TS_LOGS_DIR", dir)
}

func receiverIP(status *ipnstate.Status, host string) netip.Addr {
	host = strings.ToLower(strings.TrimSuffix(host, "."))
	literal, _ := netip.ParseAddr(host)
	var suffix string
	if status.CurrentTailnet != nil && status.CurrentTailnet.MagicDNSSuffix != "" {
		suffix = "." + strings.ToLower(strings.TrimSuffix(status.CurrentTailnet.MagicDNSSuffix, "."))
	}
	for _, peer := range status.Peer {
		if !peer.InNetworkMap {
			continue
		}
		name := strings.ToLower(strings.TrimSuffix(peer.DNSName, "."))
		match := name != "" && (host == name || strings.HasSuffix(name, suffix) && suffix != "" && host == strings.TrimSuffix(name, suffix))
		var ipv6 netip.Addr
		for _, ip := range peer.TailscaleIPs {
			if !tsaddr.IsTailscaleIP(ip) {
				continue
			}
			if ip == literal || match && ip.Is4() {
				return ip
			}
			if match {
				ipv6 = ip
			}
		}
		if ipv6.IsValid() {
			return ipv6
		}
	}
	return netip.Addr{}
}

func receiverProxy(target *url.URL, transport http.RoundTripper, prefix string, activating bool) http.Handler {
	proxy := &httputil.ReverseProxy{
		Transport:     transport,
		FlushInterval: -1,
		Rewrite: func(request *httputil.ProxyRequest) {
			request.SetURL(target)
		},
		ModifyResponse: func(response *http.Response) error {
			if response.StatusCode >= 300 && response.StatusCode < 400 && response.Header.Get("Location") != "" {
				return errors.New("receiver redirect")
			}
			return nil
		},
		ErrorHandler: func(w http.ResponseWriter, _ *http.Request, _ error) {
			w.WriteHeader(http.StatusBadGateway)
		},
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		component, path, ok := strings.Cut(strings.TrimPrefix(r.URL.Path, "/"), "/")
		allowed := r.Method == http.MethodGet || r.Method == http.MethodHead ||
			(activating && r.Method == http.MethodPost && path == "android/activate" && r.URL.RawQuery == "")
		if !ok || !allowed || r.URL.RawPath != "" ||
			subtle.ConstantTimeCompare([]byte("/"+component), []byte(prefix)) != 1 {
			http.NotFound(w, r)
			return
		}
		r.URL.Path = "/" + path
		proxy.ServeHTTP(w, r)
	})
}

//export radio345_tailnet_status
func radio345_tailnet_status() *C.char {
	bridge.Lock()
	defer bridge.Unlock()
	if bridge.active == nil {
		return nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	status, err := bridge.active.client.StatusWithoutPeers(ctx)
	if err != nil {
		return nil
	}
	value, _ := json.Marshal(struct {
		State   string `json:"state"`
		AuthURL string `json:"authURL"`
	}{status.BackendState, status.AuthURL})
	return C.CString(string(value))
}

//export radio345_tailnet_stop
func radio345_tailnet_stop() {
	bridge.Lock()
	defer bridge.Unlock()
	if current := bridge.active; current != nil {
		current.cancel()
		current.server.Close()
		current.transport.CloseIdleConnections()
		current.node.Close()
		bridge.active = nil
	}
}

func main() {}

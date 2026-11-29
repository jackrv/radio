package main

/*
#include <stdlib.h>
*/
import "C"

import (
	"encoding/json"
	"net"
	"net/netip"
	"sync/atomic"

	"tailscale.com/net/netmon"
)

// Android restricts netlink for app UIDs. Use the default network reported by ConnectivityManager.
var androidInterfaces atomic.Pointer[[]netmon.Interface]

func init() {
	netmon.RegisterInterfaceGetter(func() ([]netmon.Interface, error) {
		if current := androidInterfaces.Load(); current != nil {
			return *current, nil
		}
		return nil, nil
	})
}

//export radio345_tailnet_android_network
func radio345_tailnet_android_network(snapshot *C.char) {
	var network struct {
		Name      string
		MTU       int
		Addresses []string
	}
	if json.Unmarshal([]byte(C.GoString(snapshot)), &network) != nil {
		return
	}
	interfaces := []netmon.Interface{}
	if network.Name != "" {
		addresses := []net.Addr{}
		for _, raw := range network.Addresses {
			prefix, err := netip.ParsePrefix(raw)
			if err == nil {
				addresses = append(addresses, &net.IPNet{
					IP: prefix.Addr().AsSlice(), Mask: net.CIDRMask(prefix.Bits(), prefix.Addr().BitLen()),
				})
			}
		}
		interfaces = append(interfaces, netmon.Interface{
			Interface: &net.Interface{Name: network.Name, MTU: network.MTU, Flags: net.FlagUp | net.FlagRunning},
			AltAddrs:  addresses,
		})
	}
	androidInterfaces.Store(&interfaces)
	netmon.UpdateLastKnownDefaultRouteInterface(network.Name)
	bridge.Lock()
	defer bridge.Unlock()
	if current := bridge.active; current != nil {
		current.node.Sys().NetMon.Get().InjectEvent()
	}
}

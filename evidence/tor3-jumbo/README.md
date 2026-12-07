# TOR3 cross-rack jumbo-frame test

The tested routed path supports **9000-byte IPv4 packets without fragmentation in both directions**. It is not limited to 1500 bytes. The freshly provisioned hosts defaulted to MTU 1500; temporarily changing their endpoint MTUs to 9000 was sufficient for jumbo packets to pass. No switch or router configuration was changed.

Tested on December 6, 2026, 22:24–22:25 MST (December 7, 05:24–05:25 UTC).

## Endpoints

Rackhound's `placements.frame` identifies the rack position; the catalog's top-level `rack` field was empty. Both machines are in TOR3-DH1, in different frames and with different recorded placement switches.

| Host | Frame | Placement switch | Interface | IPv4 address | Negotiated speed | Initial MTU | Driver maximum MTU |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Ziptoad | I6 | 10.240.16.1 | eno5 | 10.241.6.26/24 | 20 Gb/s | 1500 | 9000 |
| Belome | H6 | 10.240.6.1 | ens10f0 | 10.241.2.15/24 | 1 Gb/s | 1500 | 9216 |

These were fresh Testflinger reservations using Ubuntu Noble. The only addressed physical IPv4 interface on each host was used. The routes use gateways 10.241.6.1 and 10.241.2.1 respectively. This is a routed cross-subnet test, not a direct cable or same-subnet test.

## Measurements

Each direction sent four ICMP echo requests per size. Sizes below include the 20-byte IPv4 and 8-byte ICMP headers, so a 9000-byte IP packet uses an 8972-byte ping payload.

| Endpoint MTUs | IP packet size | Ziptoad → Belome | Belome → Ziptoad |
| --- | --- | --- | --- |
| 1500 | 1500 | 4/4 received | 4/4 received |
| 1500 | 1501 | Local MTU rejection | Local MTU rejection |
| 9000 | 1500 | 4/4 received | 4/4 received |
| 9000 | 1501 | 4/4 received | 4/4 received |
| 9000 | 1600 | 4/4 received | 4/4 received |
| 9000 | 2000 | 4/4 received | 4/4 received |
| 9000 | 4000 | 4/4 received | 4/4 received |
| 9000 | 8000 | 4/4 received | 4/4 received |
| 9000 | 9000 | 4/4 received | 4/4 received |
| Restored to 1500 | 1500 | 4/4 received | 4/4 received |

The probes used `sudo ping -4 -n -I SOURCE -M probe -s PAYLOAD -c 4 -i 0.3 -W 1 TARGET`. `-M probe` sets Don't Fragment while bypassing cached path-MTU checks. Both captures show complete 9000-byte echo requests arriving with the DF flag set and fragment offset zero. This demonstrates actual jumbo traffic crossing the network, independently of the ping summaries. Captures retain packet headers with a 160-byte snapshot length.

## Restoration

Before either MTU change, a separate host-local systemd timer was armed on each host to restore its original MTU after 600 seconds. Normal completion explicitly restored both interfaces to 1500 and stopped the timers. Both capture services were stopped. The final inventory verifies that physical NIC properties, addresses, routing tables and policy rules exactly match the initial inventory. A final 1500-byte probe passed in both directions. Both Testflinger reservations were then cancelled; [release records](release.json) confirm both jobs reached `cancelled`.

## Scope and implications

This establishes a path MTU of **at least 9000 bytes** for these two TOR3-DH1 endpoints at test time. It does not establish the maximum above 9000, every TOR3 rack path, IPv6 behavior, throughput, or sustained-load loss. Belome's 1 Gb/s link does not prevent it from testing jumbo packet support.

Earlier Sunbeam deployment evidence verified 1500-byte packets while the source interfaces were configured for 1500. That measurement did not establish a 1500-byte infrastructure limit. Nexo can only use a larger underlay MTU after the physical endpoints are configured accordingly and each selected peer path is validated; this experiment does not change Nexo's physical-interface policy or the previous deployment's configuration.

## Evidence

- [Selection and placements](selection.json), [test routes](plan.json).
- [Full experiment journal and ping output](experiment.json).
- [Restoration comparison](restoration-check.json).
- [Ziptoad initial inventory](ziptoad-initial-inventory.json) and [final inventory](ziptoad-final-inventory.json).
- [Belome initial inventory](belome-initial-inventory.json) and [final inventory](belome-final-inventory.json).
- [Ziptoad decoded capture](ziptoad-capture.txt) and [pcap](ziptoad-capture.pcap).
- [Belome decoded capture](belome-capture.txt) and [pcap](belome-capture.pcap).

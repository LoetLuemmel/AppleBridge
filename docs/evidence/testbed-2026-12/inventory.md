| | dev2019 | mbp2013 | claudia | odroid-c2 | g4 | g4-classic | duo | se30 |
|---|---|---|---|---|---|---|---|---|
| Host hardware | MacBook Pro 15,2 (i7-8569U) | MacBook Pro 11,1 | MacBook Pro 11,1 | ODROID-C2, 4× Cortex-A53, 2 GB | Power Mac G4 Quicksilver, 733 MHz, 512 MB | same G4 | PowerBook Duo 230, 120 MB disk | Macintosh SE/30, 32 MB |
| Host OS | macOS 15.8.3 | macOS 11.7.11 | macOS 10.15.8 | Armbian (Debian trixie), Docker | none (native) | Mac OS X 10.4 | none | none |
| Guest CPU | emulated 68040 (Basilisk II) | emulated 68040 | emulated 68040 | emulated 68040, no JIT | PowerPC G4; daemon in OS 9's 68K emulator | as g4, inside Classic | 68030 | 68030 16 MHz |
| Guest OS | System 7.6.1, 124 MB | System 7.6.1, 124 MB | System 7.6.1, 124 MB | System 7.6.1, 128 MB | Mac OS 9.2.2 | Mac OS 9.2.2 (Classic) | System 7.1 DE | System 7.5.0 DE |
| Guest IP stack | Open Transport | Open Transport | Open Transport | Open Transport | Open Transport | OT via Mac OS X's stack | MacTCP | MacTCP 2.0.4 |
| Host-side network path | etherhelper + MACNAT (en8), fixed .244 | etherhelper + MACNAT, fixed .245 | etherhelper + MACNAT (Wi-Fi), fixed .246 | ether tun → br0, own MAC, DHCP .248 | own NIC, .239 | shares OS X's .233 | Ethernet (MacTCP; EtherTalk) | Asanté Ethernet (or RS-422 serial) |
| Display | 1024×768, 8 bit | 1024×768 | 1024×768 | 1024×768 | 1024×768, 256 colours | 1024×768 | Duo Dock, external 1152×870, colour; full frame intermittent | 512×342, 1 bit |
| Host pointer path | cliclick (hub) | cliclick over ssh | cliclick over ssh | xdotool in container | none | none | none (no keyboard or mouse attached) | none |
| Watchdogs | hang + dialog | hang + dialog | hang + dialog | hang + dialog + c2watch | none (hw row) | none | none | none |
| Hub ports | 9000/9001 | 9010/9011 | 9020/9021 | 9030/9031 | 9090/9091 | 9090/9091 | 9040/9041 | 9060/9061 |
| Daemon (at measurement) | 0.8d66 | 0.8d64 | 0.8d53 | 0.8d64 | 0.8d66 | 0.8d66 | 0.8d66 (updated in run 3) | 0.8d53, updated to 0.8d66 after run 2 |

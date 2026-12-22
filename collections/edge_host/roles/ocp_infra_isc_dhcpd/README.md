# Ansible role: `ocp_infra_isc_dhcpd`

Install and configure an ISC DHCP server.

PXE clients are answered inside the subnet when hardware discovery is on. A user-class of `iPXE` is offered `isc_dhcpd_ipxe_boot_url`. Architecture `00:07` or `00:09` is offered `ipxe.efi`. Every other architecture, including BIOS `00:00`, is offered `ipxe.pxe`. With `hw_collector_enabled` false the plays that apply this role do not configure or start it.

Secure Boot must be off before a machine PXE-boots for hardware discovery. iPXE is unsigned and there is no shim.

<a id="toc"></a>
<!-- ANSIBLE DOCSMITH TOC START -->
* [Role variables](#variables)
  * [`isc_dhcpd_subnet`](#variable-isc_dhcpd_subnet)
  * [`isc_dhcpd_netmask`](#variable-isc_dhcpd_netmask)
  * [`isc_dhcpd_start_ip`](#variable-isc_dhcpd_start_ip)
  * [`isc_dhcpd_end_ip`](#variable-isc_dhcpd_end_ip)
  * [`isc_dhcpd_network_gateway`](#variable-isc_dhcpd_network_gateway)
  * [`isc_dhcpd_domain_name`](#variable-isc_dhcpd_domain_name)
  * [`isc_dhcpd_dns1`](#variable-isc_dhcpd_dns1)
  * [`isc_dhcpd_ntp`](#variable-isc_dhcpd_ntp)
  * [`isc_dhcpd_pxe_next_server`](#variable-isc_dhcpd_pxe_next_server)
  * [`isc_dhcpd_ipxe_http_port`](#variable-isc_dhcpd_ipxe_http_port)
  * [`isc_dhcpd_ipxe_boot_url`](#variable-isc_dhcpd_ipxe_boot_url)
  * [`isc_dhcpd_hosts`](#variable-isc_dhcpd_hosts)
    * [`isc_dhcpd_hosts['fqdn']`](#variable-isc_dhcpd_hosts-sub-fqdn)
    * [`isc_dhcpd_hosts['mac']`](#variable-isc_dhcpd_hosts-sub-mac)
    * [`isc_dhcpd_hosts['ipv4_ip']`](#variable-isc_dhcpd_hosts-sub-ipv4_ip)
<!-- ANSIBLE DOCSMITH TOC END -->

<!-- ANSIBLE DOCSMITH MAIN START -->

## Role variables<a id="variables"></a>

The following variables can be configured for this role:

| Variable | Type | Required | Default | Description (abstract) |
|----------|------|----------|---------|------------------------|
| `isc_dhcpd_subnet` | `str` | Yes | N/A | Subnet to set in the DHCP configuration. |
| `isc_dhcpd_netmask` | `str` | Yes | N/A | Subnet mask for the subnet being configured. |
| `isc_dhcpd_start_ip` | `str` | Yes | N/A | Starting IP address of block to offer clients making DHCP requests. |
| `isc_dhcpd_end_ip` | `str` | Yes | N/A | Ending IP address of block to offer clients making DHCP requests. |
| `isc_dhcpd_network_gateway` | `str` | Yes | N/A | Network gateway IP address for subnet. |
| `isc_dhcpd_domain_name` | `str` | Yes | N/A | Domain name for subnet. |
| `isc_dhcpd_dns1` | `str` | Yes | N/A | First DNS server IP address for subnet. |
| `isc_dhcpd_ntp` | `str` | Yes | N/A | NTP server IP address for subnet. |
| `isc_dhcpd_pxe_next_server` | `str` | Yes | N/A | When responding to PXE clients, value to return as the next server. |
| `isc_dhcpd_ipxe_http_port` | `int` | No | `8080` | Standalone port in the iPXE script URL. When hardware discovery is on, `deploy_airgap_bastion.yml` asserts this equals `pxe_http_port` and sets both to that one port. |
| `isc_dhcpd_ipxe_boot_url` | `str` | No | `http://<next-server>:<port>/ipxe/boot.ipxe` | Filename for a client whose user-class is `iPXE`. Set the whole URL to use another host. |
| `isc_dhcpd_hosts` | `list` | Yes | N/A | List of hosts to assign static properties. |

### `isc_dhcpd_subnet`<a id="variable-isc_dhcpd_subnet"></a>

[*⇑ Back to ToC ⇑*](#toc)

Subnet to set in the DHCP configuration.

- **Type**: `str`
- **Required**: Yes



### `isc_dhcpd_netmask`<a id="variable-isc_dhcpd_netmask"></a>

[*⇑ Back to ToC ⇑*](#toc)

Subnet mask for the subnet being configured.

- **Type**: `str`
- **Required**: Yes



### `isc_dhcpd_start_ip`<a id="variable-isc_dhcpd_start_ip"></a>

[*⇑ Back to ToC ⇑*](#toc)

Starting IP address of block to offer clients making DHCP requests.

- **Type**: `str`
- **Required**: Yes



### `isc_dhcpd_end_ip`<a id="variable-isc_dhcpd_end_ip"></a>

[*⇑ Back to ToC ⇑*](#toc)

Ending IP address of block to offer clients making DHCP requests.

- **Type**: `str`
- **Required**: Yes



### `isc_dhcpd_network_gateway`<a id="variable-isc_dhcpd_network_gateway"></a>

[*⇑ Back to ToC ⇑*](#toc)

Network gateway IP address for subnet.

- **Type**: `str`
- **Required**: Yes



### `isc_dhcpd_domain_name`<a id="variable-isc_dhcpd_domain_name"></a>

[*⇑ Back to ToC ⇑*](#toc)

Domain name for subnet.

- **Type**: `str`
- **Required**: Yes



### `isc_dhcpd_dns1`<a id="variable-isc_dhcpd_dns1"></a>

[*⇑ Back to ToC ⇑*](#toc)

First DNS server IP address for subnet.

- **Type**: `str`
- **Required**: Yes



### `isc_dhcpd_ntp`<a id="variable-isc_dhcpd_ntp"></a>

[*⇑ Back to ToC ⇑*](#toc)

NTP server IP address for subnet.

- **Type**: `str`
- **Required**: Yes



### `isc_dhcpd_pxe_next_server`<a id="variable-isc_dhcpd_pxe_next_server"></a>

[*⇑ Back to ToC ⇑*](#toc)

When responding to PXE clients, value to return as the next server.

- **Type**: `str`
- **Required**: Yes

### `isc_dhcpd_ipxe_http_port`<a id="variable-isc_dhcpd_ipxe_http_port"></a>

[*⇑ Back to ToC ⇑*](#toc)

Standalone port for the default iPXE script URL. Host httpd listens on 8080. When hardware discovery is on, `deploy_airgap_bastion.yml` enforces equality with `pxe_http_port` on `hw_discovery` and sets both to that one port. A run that does not use that play keeps this default.

- **Type**: `int`
- **Required**: No
- **Default**: `8080`

### `isc_dhcpd_ipxe_boot_url`<a id="variable-isc_dhcpd_ipxe_boot_url"></a>

[*⇑ Back to ToC ⇑*](#toc)

Filename offered to a client whose user-class is `iPXE`. The default is `http://<isc_dhcpd_pxe_next_server>:<isc_dhcpd_ipxe_http_port>/ipxe/boot.ipxe`. Set the whole URL to point the script at another host. No site address is built in.

- **Type**: `str`
- **Required**: No
- **Default**: composed from `isc_dhcpd_pxe_next_server` and `isc_dhcpd_ipxe_http_port`



### `isc_dhcpd_hosts`<a id="variable-isc_dhcpd_hosts"></a>

[*⇑ Back to ToC ⇑*](#toc)

List of hosts to assign static properties.

- **Type**: `list`
- **Required**: Yes
- **List Elements**: `dict`

#### `isc_dhcpd_hosts['fqdn']`<a id="variable-isc_dhcpd_hosts-sub-fqdn"></a>

[*⇑ Back to ToC ⇑*](#toc)

Fully-qualified domain name to assign the host.

- **Type**: `str`
- **Required**: Yes

#### `isc_dhcpd_hosts['mac']`<a id="variable-isc_dhcpd_hosts-sub-mac"></a>

[*⇑ Back to ToC ⇑*](#toc)

Media Access Control (MAC) hardware address for the host.

- **Type**: `str`
- **Required**: Yes

#### `isc_dhcpd_hosts['ipv4_ip']`<a id="variable-isc_dhcpd_hosts-sub-ipv4_ip"></a>

[*⇑ Back to ToC ⇑*](#toc)

Internet Protocol Version 4 address to assign the host.

- **Type**: `str`
- **Required**: Yes




<!-- ANSIBLE DOCSMITH MAIN END -->

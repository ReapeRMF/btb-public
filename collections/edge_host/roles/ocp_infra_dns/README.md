# Ansible role: `ocp_infra_dns`

Install BIND and configure DNS zones for the service

<a id="toc"></a>
<!-- ANSIBLE DOCSMITH TOC START -->
* [Role variables](#variables)
  * [`ocp_infra_dns_tsig_algorithm`](#variable-ocp_infra_dns_tsig_algorithm)
  * [`ocp_infra_dns_tsig_key_name`](#variable-ocp_infra_dns_tsig_key_name)
  * [`ocp_infra_dns_tsig_key_filename`](#variable-ocp_infra_dns_tsig_key_filename)
  * [`ocp_infra_dns_allow_query`](#variable-ocp_infra_dns_allow_query)
  * [`ocp_infra_dns_forwarders`](#variable-ocp_infra_dns_forwarders)
  * [`ocp_infra_dns_zones`](#variable-ocp_infra_dns_zones)
    * [`ocp_infra_dns_zones['name']`](#variable-ocp_infra_dns_zones-sub-name)
    * [`ocp_infra_dns_zones['type']`](#variable-ocp_infra_dns_zones-sub-type)
    * [`ocp_infra_dns_zones['file']`](#variable-ocp_infra_dns_zones-sub-file)
    * [`ocp_infra_dns_zones['ttl']`](#variable-ocp_infra_dns_zones-sub-ttl)
    * [`ocp_infra_dns_zones['soa']`](#variable-ocp_infra_dns_zones-sub-soa)
      * [`ocp_infra_dns_zones['soa']['primary_nameserver']`](#variable-ocp_infra_dns_zones-sub-soa-sub-primary_nameserver)
      * [`ocp_infra_dns_zones['soa']['email']`](#variable-ocp_infra_dns_zones-sub-soa-sub-email)
      * [`ocp_infra_dns_zones['soa']['refresh']`](#variable-ocp_infra_dns_zones-sub-soa-sub-refresh)
      * [`ocp_infra_dns_zones['soa']['retry']`](#variable-ocp_infra_dns_zones-sub-soa-sub-retry)
      * [`ocp_infra_dns_zones['soa']['expire']`](#variable-ocp_infra_dns_zones-sub-soa-sub-expire)
      * [`ocp_infra_dns_zones['soa']['minimum']`](#variable-ocp_infra_dns_zones-sub-soa-sub-minimum)
    * [`ocp_infra_dns_zones['nameservers']`](#variable-ocp_infra_dns_zones-sub-nameservers)
    * [`ocp_infra_dns_zones['records']`](#variable-ocp_infra_dns_zones-sub-records)
<!-- ANSIBLE DOCSMITH TOC END -->

<!-- ANSIBLE DOCSMITH MAIN START -->

## Role variables<a id="variables"></a>

The following variables can be configured for this role:

| Variable | Type | Required | Default | Description (abstract) |
|----------|------|----------|---------|------------------------|
| `ocp_infra_dns_tsig_algorithm` | `str` | No | `"hmac-sha512"` | Encryption algorithm used when generating TSIG key. |
| `ocp_infra_dns_tsig_key_name` | `str` | No | `"dns-tsig"` | Name to give the key when generating TSIG key. |
| `ocp_infra_dns_tsig_key_filename` | `str` | No | `"dns-tsig.key"` | Name of the file when saving the generated TSIG key. |
| `ocp_infra_dns_allow_query` | `list` | No | `['localhost']` | List of hosts/networks allowed to query the server. |
| `ocp_infra_dns_forwarders` | `list` | No | `['8.8.8.8']` | List of target hosts to forward requests not resolvable in local zones. |
| `ocp_infra_dns_zones` | `list` | No | `[{'ocp_infra_dns_zones_name': '0.0.127.in-addr.arpa', 'ocp_infra_dns_zones_type': 'master', 'ocp_infra_dns_zones_file': 'db.127.0.0', 'ocp_infra_dns_zones_serial': 2026071101, 'ocp_infra_dns_zones_ttl': '3d'}]` | List of zones to manage. |

### `ocp_infra_dns_tsig_algorithm`<a id="variable-ocp_infra_dns_tsig_algorithm"></a>

[*⇑ Back to ToC ⇑*](#toc)

Encryption algorithm used when generating TSIG key.

- **Type**: `str`
- **Required**: No
- **Default**: `"hmac-sha512"`



### `ocp_infra_dns_tsig_key_name`<a id="variable-ocp_infra_dns_tsig_key_name"></a>

[*⇑ Back to ToC ⇑*](#toc)

Name to give the key when generating TSIG key.

- **Type**: `str`
- **Required**: No
- **Default**: `"dns-tsig"`



### `ocp_infra_dns_tsig_key_filename`<a id="variable-ocp_infra_dns_tsig_key_filename"></a>

[*⇑ Back to ToC ⇑*](#toc)

Name of the file when saving the generated TSIG key.

- **Type**: `str`
- **Required**: No
- **Default**: `"dns-tsig.key"`



### `ocp_infra_dns_allow_query`<a id="variable-ocp_infra_dns_allow_query"></a>

[*⇑ Back to ToC ⇑*](#toc)

List of hosts/networks allowed to query the server.

- **Type**: `list`
- **Required**: No
- **Default**: `['localhost']`
- **List Elements**: `str`



### `ocp_infra_dns_forwarders`<a id="variable-ocp_infra_dns_forwarders"></a>

[*⇑ Back to ToC ⇑*](#toc)

List of target hosts to forward requests not resolvable in local zones.

- **Type**: `list`
- **Required**: No
- **Default**: `['8.8.8.8']`
- **List Elements**: `str`



### `ocp_infra_dns_zones`<a id="variable-ocp_infra_dns_zones"></a>

[*⇑ Back to ToC ⇑*](#toc)

List of zones to manage.

- **Type**: `list`
- **Required**: No
- **Default**: `[{'ocp_infra_dns_zones_name': '0.0.127.in-addr.arpa', 'ocp_infra_dns_zones_type': 'master', 'ocp_infra_dns_zones_file': 'db.127.0.0', 'ocp_infra_dns_zones_serial': 2026071101, 'ocp_infra_dns_zones_ttl': '3d'}]`
- **List Elements**: `dict`

#### `ocp_infra_dns_zones['name']`<a id="variable-ocp_infra_dns_zones-sub-name"></a>

[*⇑ Back to ToC ⇑*](#toc)

Name of the zone.

- **Type**: `str`
- **Required**: No

#### `ocp_infra_dns_zones['type']`<a id="variable-ocp_infra_dns_zones-sub-type"></a>

[*⇑ Back to ToC ⇑*](#toc)

Type of zone (i.e., master, slave, forward, etc.).

- **Type**: `str`
- **Required**: No

#### `ocp_infra_dns_zones['file']`<a id="variable-ocp_infra_dns_zones-sub-file"></a>

[*⇑ Back to ToC ⇑*](#toc)

Name of the zone configuration file.

- **Type**: `str`
- **Required**: No

#### `ocp_infra_dns_zones['ttl']`<a id="variable-ocp_infra_dns_zones-sub-ttl"></a>

[*⇑ Back to ToC ⇑*](#toc)

Default time-to-live (TTL) of the zone configuration.

- **Type**: `str`
- **Required**: No

#### `ocp_infra_dns_zones['soa']`<a id="variable-ocp_infra_dns_zones-sub-soa"></a>

[*⇑ Back to ToC ⇑*](#toc)

Start of authority (SOA) record for the zone.

- **Type**: `dict`
- **Required**: No
- **Default**: `{'primary_nameserver': 'seed.example.internal.', 'email': 'root.seed.example.internal.', 'refresh': '3h', 'retry': '1h', 'expire': '1w', 'minimum': '1h'}`

##### `ocp_infra_dns_zones['soa']['primary_nameserver']`<a id="variable-ocp_infra_dns_zones-sub-soa-sub-primary_nameserver"></a>

[*⇑ Back to ToC ⇑*](#toc)

Primary nameserver for the zone.

- **Type**: `str`
- **Required**: No
- **Default**: `"seed.example.internal."`

##### `ocp_infra_dns_zones['soa']['email']`<a id="variable-ocp_infra_dns_zones-sub-soa-sub-email"></a>

[*⇑ Back to ToC ⇑*](#toc)

Administrator email address.

- **Type**: `str`
- **Required**: No
- **Default**: `"root@seed.example.internal."`

##### `ocp_infra_dns_zones['soa']['refresh']`<a id="variable-ocp_infra_dns_zones-sub-soa-sub-refresh"></a>

[*⇑ Back to ToC ⇑*](#toc)

Refresh value for secondary zones to poll for updates.

- **Type**: `str`
- **Required**: No
- **Default**: `"3h"`

##### `ocp_infra_dns_zones['soa']['retry']`<a id="variable-ocp_infra_dns_zones-sub-soa-sub-retry"></a>

[*⇑ Back to ToC ⇑*](#toc)

Value for secondary zones to retry polling for updates after failures.

- **Type**: `str`
- **Required**: No
- **Default**: `"1h"`

##### `ocp_infra_dns_zones['soa']['expire']`<a id="variable-ocp_infra_dns_zones-sub-soa-sub-expire"></a>

[*⇑ Back to ToC ⇑*](#toc)

Value for secondary zones to serve records after losing contact with the primary.

- **Type**: `str`
- **Required**: No
- **Default**: `"1w"`

##### `ocp_infra_dns_zones['soa']['minimum']`<a id="variable-ocp_infra_dns_zones-sub-soa-sub-minimum"></a>

[*⇑ Back to ToC ⇑*](#toc)

Value for negative caching TTL.

- **Type**: `str`
- **Required**: No
- **Default**: `"1h"`


#### `ocp_infra_dns_zones['nameservers']`<a id="variable-ocp_infra_dns_zones-sub-nameservers"></a>

[*⇑ Back to ToC ⇑*](#toc)

List of zone nameservers

- **Type**: `list`
- **Required**: No
- **Default**: `['seed.example.internal.']`

#### `ocp_infra_dns_zones['records']`<a id="variable-ocp_infra_dns_zones-sub-records"></a>

[*⇑ Back to ToC ⇑*](#toc)

List of record types for the zone.

- **Type**: `list`
- **Required**: No
- **Default**: `[{'a': None}]`




<!-- ANSIBLE DOCSMITH MAIN END -->

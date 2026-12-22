# Ansible role: `ocp_infra_libvirt`

Add virtual machines with basic properties in libvirt.

<a id="toc"></a>
<!-- ANSIBLE DOCSMITH TOC START -->
* [Role variables](#variables)
  * [`ocp_infra_libvirt_vms`](#variable-ocp_infra_libvirt_vms)
    * [`ocp_infra_libvirt_vms['name']`](#variable-ocp_infra_libvirt_vms-sub-name)
    * [`ocp_infra_libvirt_vms['autostart']`](#variable-ocp_infra_libvirt_vms-sub-autostart)
    * [`ocp_infra_libvirt_vms['memory']`](#variable-ocp_infra_libvirt_vms-sub-memory)
    * [`ocp_infra_libvirt_vms['vcpus']`](#variable-ocp_infra_libvirt_vms-sub-vcpus)
    * [`ocp_infra_libvirt_vms['disk_size']`](#variable-ocp_infra_libvirt_vms-sub-disk_size)
    * [`ocp_infra_libvirt_vms['network_bridge']`](#variable-ocp_infra_libvirt_vms-sub-network_bridge)
    * [`ocp_infra_libvirt_vms['os_info']`](#variable-ocp_infra_libvirt_vms-sub-os_info)
    * [`ocp_infra_libvirt_vms['pxe']`](#variable-ocp_infra_libvirt_vms-sub-pxe)
<!-- ANSIBLE DOCSMITH TOC END -->

<!-- ANSIBLE DOCSMITH MAIN START -->

## Role variables<a id="variables"></a>

The following variables can be configured for this role:

| Variable | Type | Required | Default | Description (abstract) |
|----------|------|----------|---------|------------------------|
| `ocp_infra_libvirt_vms` | `list` | No | `[{'name': 'demo-vm', 'autostart': True, 'memory': 4096, 'vcpus': 2, 'disk_size': 100, 'network_bridge': 'br0', 'osinfo': {'name': 'rhel9-unknown'}, 'pxe': True}]` | A list of virtual machines to create in libvirt. |

### `ocp_infra_libvirt_vms`<a id="variable-ocp_infra_libvirt_vms"></a>

[*⇑ Back to ToC ⇑*](#toc)

A list of virtual machines to create in libvirt.

- **Type**: `list`
- **Required**: No
- **Default**: `[{'name': 'demo-vm', 'autostart': True, 'memory': 4096, 'vcpus': 2, 'disk_size': 100, 'network_bridge': 'br0', 'osinfo': {'name': 'rhel9-unknown'}, 'pxe': True}]`
- **List Elements**: `dict`

#### `ocp_infra_libvirt_vms['name']`<a id="variable-ocp_infra_libvirt_vms-sub-name"></a>

[*⇑ Back to ToC ⇑*](#toc)

Name of the virtual machine.

- **Type**: `str`
- **Required**: No
- **Default**: `"demo-vm"`

#### `ocp_infra_libvirt_vms['autostart']`<a id="variable-ocp_infra_libvirt_vms-sub-autostart"></a>

[*⇑ Back to ToC ⇑*](#toc)

If true, set the virtual machine to start at host boot.

- **Type**: `bool`
- **Required**: No
- **Default**: `true`

#### `ocp_infra_libvirt_vms['memory']`<a id="variable-ocp_infra_libvirt_vms-sub-memory"></a>

[*⇑ Back to ToC ⇑*](#toc)

Amount of RAM, in Megabytes, to assign to the virtual machine.

- **Type**: `int`
- **Required**: No
- **Default**: `4096`

#### `ocp_infra_libvirt_vms['vcpus']`<a id="variable-ocp_infra_libvirt_vms-sub-vcpus"></a>

[*⇑ Back to ToC ⇑*](#toc)

Number of virtual CPUs to assign to the virtual machine.

- **Type**: `int`
- **Required**: No
- **Default**: `2`

#### `ocp_infra_libvirt_vms['disk_size']`<a id="variable-ocp_infra_libvirt_vms-sub-disk_size"></a>

[*⇑ Back to ToC ⇑*](#toc)

Size of the virtual disk, in Gigabytes, to assign to the virtual machine.

- **Type**: `int`
- **Required**: No
- **Default**: `100`

#### `ocp_infra_libvirt_vms['network_bridge']`<a id="variable-ocp_infra_libvirt_vms-sub-network_bridge"></a>

[*⇑ Back to ToC ⇑*](#toc)

Network bridge device to attach to the virtual machine.

- **Type**: `str`
- **Required**: No
- **Default**: `"br0"`

#### `ocp_infra_libvirt_vms['os_info']`<a id="variable-ocp_infra_libvirt_vms-sub-os_info"></a>

[*⇑ Back to ToC ⇑*](#toc)

Guest operating system information.

- **Type**: `dict`
- **Required**: No
- **Default**: `[{'name': 'rhel9-unknown'}]`

#### `ocp_infra_libvirt_vms['pxe']`<a id="variable-ocp_infra_libvirt_vms-sub-pxe"></a>

[*⇑ Back to ToC ⇑*](#toc)

If true, enable the PXE boot option in the virtual machine.

- **Type**: `bool`
- **Required**: No
- **Default**: `true`




<!-- ANSIBLE DOCSMITH MAIN END -->

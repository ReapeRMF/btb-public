# Ansible role: `ocp_infra_container_image`

Pull container image from a registry, save to local disk/media, or load from local disk/media.

<a id="toc"></a>
<!-- ANSIBLE DOCSMITH TOC START -->
* [Role variables](#variables)
  * [`ocp_infra_container_image_podman_authfile`](#variable-ocp_infra_container_image_podman_authfile)
  * [`ocp_infra_container_image_images`](#variable-ocp_infra_container_image_images)
    * [`ocp_infra_container_image_images['name']`](#variable-ocp_infra_container_image_images-sub-name)
    * [`ocp_infra_container_image_images['image']`](#variable-ocp_infra_container_image_images-sub-image)
    * [`ocp_infra_container_image_images['pull']`](#variable-ocp_infra_container_image_images-sub-pull)
    * [`ocp_infra_container_image_images['save']`](#variable-ocp_infra_container_image_images-sub-save)
    * [`ocp_infra_container_image_images['load']`](#variable-ocp_infra_container_image_images-sub-load)
    * [`ocp_infra_container_image_images['storage_dir']`](#variable-ocp_infra_container_image_images-sub-storage_dir)
<!-- ANSIBLE DOCSMITH TOC END -->

<!-- ANSIBLE DOCSMITH MAIN START -->

## Role variables<a id="variables"></a>

The following variables can be configured for this role:

| Variable | Type | Required | Default | Description (abstract) |
|----------|------|----------|---------|------------------------|
| `ocp_infra_container_image_podman_authfile` | `str` | No | `"/root/.docker/config.json"` | Full path to credentials file for registries requiring authentication. |
| `ocp_infra_container_image_images` | `list` | No | `[{'container_image_images_name': 'quay', 'container_image_images_image': 'registry.redhat.io/quay/quay-rhel9:v3.17.0', 'container_image_images_pull': True, 'container_image_images_save': False, 'container_image_images_load': False, 'container_image_images_storage_dir': '/var/ocp/html/pub/images/quay'}, {'container_image_images_name': 'postgresql-quay', 'container_image_images_image': 'registry.redhat.io/rhel9/postgresql-15', 'container_image_images_pull': True, 'container_image_images_save': False, 'container_image_images_load': False, 'container_image_images_storage_dir': '/var/ocp/html/pub/images/rhel9'}, {'container_image_images_name': 'redis-quay', 'container_image_images_image': 'registry.redhat.io/rhel9/redis-6:latest', 'container_image_images_pull': True, 'container_image_images_save': False, 'container_image_images_load': False, 'container_image_images_storage_dir': '/var/ocp/html/pub/images/rhel9'}]` | List of container images to act upon. Actions include pull, save, and load. |

### `ocp_infra_container_image_podman_authfile`<a id="variable-ocp_infra_container_image_podman_authfile"></a>

[*⇑ Back to ToC ⇑*](#toc)

Full path to credentials file for registries requiring authentication.

- **Type**: `str`
- **Required**: No
- **Default**: `"/root/.docker/config.json"`



### `ocp_infra_container_image_images`<a id="variable-ocp_infra_container_image_images"></a>

[*⇑ Back to ToC ⇑*](#toc)

List of container images to act upon.  Actions include pull, save, and load.

- **Type**: `list`
- **Required**: No
- **Default**: `[{'container_image_images_name': 'quay', 'container_image_images_image': 'registry.redhat.io/quay/quay-rhel9:v3.17.0', 'container_image_images_pull': True, 'container_image_images_save': False, 'container_image_images_load': False, 'container_image_images_storage_dir': '/var/ocp/html/pub/images/quay'}, {'container_image_images_name': 'postgresql-quay', 'container_image_images_image': 'registry.redhat.io/rhel9/postgresql-15', 'container_image_images_pull': True, 'container_image_images_save': False, 'container_image_images_load': False, 'container_image_images_storage_dir': '/var/ocp/html/pub/images/rhel9'}, {'container_image_images_name': 'redis-quay', 'container_image_images_image': 'registry.redhat.io/rhel9/redis-6:latest', 'container_image_images_pull': True, 'container_image_images_save': False, 'container_image_images_load': False, 'container_image_images_storage_dir': '/var/ocp/html/pub/images/rhel9'}]`
- **List Elements**: `dict`

#### `ocp_infra_container_image_images['name']`<a id="variable-ocp_infra_container_image_images-sub-name"></a>

[*⇑ Back to ToC ⇑*](#toc)

Common name of the container image. When the `save` or `load` option is true, this value is used as the filename, with a .tar file extension automatically added.

- **Type**: `str`
- **Required**: Yes

#### `ocp_infra_container_image_images['image']`<a id="variable-ocp_infra_container_image_images-sub-image"></a>

[*⇑ Back to ToC ⇑*](#toc)

Name of the container image. Can include the full registry URI and path (when pulling). For registries requiring authentication, relies on the [`ocp_infra_container_image_podman_authfile`](#variable-ocp_infra_container_image_podman_authfile) option.

- **Type**: `str`
- **Required**: Yes

#### `ocp_infra_container_image_images['pull']`<a id="variable-ocp_infra_container_image_images-sub-pull"></a>

[*⇑ Back to ToC ⇑*](#toc)

If true, the container image is pulled from a registry.

- **Type**: `bool`
- **Required**: No

#### `ocp_infra_container_image_images['save']`<a id="variable-ocp_infra_container_image_images-sub-save"></a>

[*⇑ Back to ToC ⇑*](#toc)

If true, the container image is saved to local drive/media.  Images must first be pulled or loaded before being saved.

- **Type**: `bool`
- **Required**: No

#### `ocp_infra_container_image_images['load']`<a id="variable-ocp_infra_container_image_images-sub-load"></a>

[*⇑ Back to ToC ⇑*](#toc)

If true, the container image is loaded from local drive/media. Since images are either pulled or loaded, not both simultaneously, this value should be the opposite value of the `pull` boolean.

- **Type**: `bool`
- **Required**: No

#### `ocp_infra_container_image_images['storage_dir']`<a id="variable-ocp_infra_container_image_images-sub-storage_dir"></a>

[*⇑ Back to ToC ⇑*](#toc)

Path to image location on local drive/media when `save` or `load` is true.

- **Type**: `str`
- **Required**: No




<!-- ANSIBLE DOCSMITH MAIN END -->

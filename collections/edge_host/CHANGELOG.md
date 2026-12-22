# btb.edge_host

## Unreleased

- New role `ocp_cluster_admin_user` and playbook `ocp-cluster-admin-user.yaml`: create an
  htpasswd `ocpadmin` cluster-admin user. Step 04 calls it. `ocp_cluster_admin_user_enabled`
  (default true) turns it off.

## 1.0.0

In-repo collection. Not published to Ansible Galaxy. The edge host
tree lives in this directory. Role directories are flat snake_case
names. See [docs/upgrading.md](../../docs/upgrading.md).

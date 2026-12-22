# `ocp_cluster_pre_install`

Step 02 ("02- Preconfigure OCP Cluster",
`playbooks/ocp-preinstall-config.yaml`). It updates the CA trust on this
host, renders `install-config.yaml` and `agent-config.yaml` from the edge
vars, and on bare metal builds the agent ISO.

## Hard dependency: `ocp_cluster_agent_iso`

On bare metal the ISO is built by the `ocp_cluster_agent_iso` role
(`tasks/ocp-generate-install-files.yaml`). It must be beside this role
(`collections/edge_host/roles/`) or on the roles path; the step stops with
a clear message when it is not. Copying this role out on its own for bare
metal means copying that role too. vSphere runs do not use it.

## Re-run behavior (changed with the step 03 install play)

Step 02 used to run `openshift-install agent create image` on every run.
It now goes through `ocp_cluster_agent_iso`, so a re-run:

- does not rebuild the ISO when the rendered pair and the installer are
  unchanged;
- refuses to rebuild once the nodes booted from the ISO, or the install
  started or finished (`.btb-nodes-booted.json`,
  `.btb-install-started.json`, `.btb-install-complete.json`), unless
  `ocp_cluster_install_force=true`;
- refuses an `install-config.yaml` without `imageDigestSources` and an
  `additionalTrustBundle` (the air-gap preflight). The template fills
  `additionalTrustBundle` only when the mirror CA is staged, so stage it
  first, or set `ocp_cluster_agent_iso_airgapped=false` for a connected
  install.

See `docs/ocp-install.md` and the `ocp_cluster_agent_iso` README.

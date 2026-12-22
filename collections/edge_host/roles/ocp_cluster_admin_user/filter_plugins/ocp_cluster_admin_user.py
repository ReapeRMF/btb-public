"""JSON-patch builder for the OAuth identityProviders list.

The role never writes the whole list. It adds its own provider, or replaces
the one entry with its name, and leaves every other provider alone.
"""
from __future__ import absolute_import, division, print_function

__metaclass__ = type

from ansible.errors import AnsibleFilterError

LIST_PATH = "/spec/identityProviders"


IDP_REPLACE_FLAG = "ocp_cluster_admin_user_idp_replace_existing"


def _is_ours(entry, provider):
    """True when entry is this role's own provider with other settings.

    Ours means an HTPasswd provider that reads the same secret. A provider of
    another type, or one that reads another secret, belongs to someone else.
    """
    if entry.get("type") != "HTPasswd" or provider.get("type") != "HTPasswd":
        return False
    ours = ((provider.get("htpasswd") or {}).get("fileData") or {}).get("name")
    theirs = ((entry.get("htpasswd") or {}).get("fileData") or {}).get("name")
    return bool(ours) and theirs == ours


def ocp_cluster_admin_user_idp_patch(existing, provider, replace_existing=False):
    """Return the JSON-patch operations that put `provider` in the list.

    existing: spec.identityProviders from `oc get oauth cluster -o json`.
        None, a missing key, or [] mean no providers yet.
    provider: the one entry this role owns. It needs a name.
    replace_existing: allow replacing a same-named entry that is not ours.
    Returns [] when the list already holds an identical entry.
    """
    if not isinstance(provider, dict) or not provider.get("name"):
        raise AnsibleFilterError("the identity provider needs a non-empty name")
    if existing in (None, ""):
        existing = None
    elif not isinstance(existing, list):
        raise AnsibleFilterError(
            "spec.identityProviders must be a list, got %s" % type(existing).__name__
        )
    if existing is None:
        return [{"op": "add", "path": LIST_PATH, "value": [provider]}]
    for index, entry in enumerate(existing):
        if isinstance(entry, dict) and entry.get("name") == provider["name"]:
            if entry == provider:
                return []
            if not _is_ours(entry, provider) and not replace_existing:
                raise AnsibleFilterError(
                    "oauth/cluster already has an identity provider named '%s' with other "
                    "settings, and it is not this role's HTPasswd provider. Nothing was "
                    "changed. Rename it on the cluster, set ocp_cluster_admin_user_idp_name "
                    "to another name, or set %s: true to replace that one entry."
                    % (provider["name"], IDP_REPLACE_FLAG)
                )
            # The test op makes the patch fail, not clobber, if another
            # writer moved the entry since it was read.
            return [
                {"op": "test", "path": "%s/%d/name" % (LIST_PATH, index), "value": provider["name"]},
                {"op": "replace", "path": "%s/%d" % (LIST_PATH, index), "value": provider},
            ]
    return [{"op": "add", "path": LIST_PATH + "/-", "value": provider}]


class FilterModule(object):
    def filters(self):
        return {"ocp_cluster_admin_user_idp_patch": ocp_cluster_admin_user_idp_patch}

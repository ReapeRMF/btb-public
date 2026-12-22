# quay

Robot tokens are encrypted outside `/etc/quay` and the temporary directory is
removed when the task ends.

If `mirror_pull` is created and `mirror_push` then fails, Quay will not show
the `mirror_pull` token again and this task refuses to replace that robot
while the vault file is missing. Remove the `mirror_pull` robot in Quay, or
restore `/etc/quay/mirror-robot-tokens.yml`, and rerun the task.

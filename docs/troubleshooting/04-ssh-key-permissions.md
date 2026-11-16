# 04: Wrong permissions on authorized_keys lock the operator out

Raw output: [`raw-T4-ssh-key-permissions.log`](../evidence/raw-T4-ssh-key-permissions.log)
and the first attempt [`raw-T4a-ansible-did-not-fix-key-mode.log`](../evidence/raw-T4a-ansible-did-not-fix-key-mode.log).

**Break.** `chmod 0666 /home/opsadmin/.ssh/authorized_keys` on ubuntu01, the
kind of "make it work" change someone makes while debugging.

**Symptom.** `opsadmin@10.88.20.12: Permission denied (publickey).` The key, the
user and the network are all unchanged.

**Diagnosis.**

1. Client side, `ssh -v`: the client offers the right key
   (`Offering public key: /keys/ops_ed25519 ED25519 SHA256:k0EG…`), and the
   server answers `Authentications that can continue: publickey`, which means it
   did not accept it. So it is not a network or wrong-key problem.
2. Server side, the journal says exactly why:

   ```
   sshd[7475]: Authentication refused: bad ownership or modes for file /home/opsadmin/.ssh/authorized_keys
   ```

   With `StrictModes yes` (the default), sshd ignores key files that other users
   could write, because anyone who can edit that file can log in as the user.
3. `ls -l` shows `-rw-rw-rw-` on authorized_keys.

**Fix.** `ansible-playbook playbooks/site.yml --limit ubuntu01`: `changed=1`
(`opsadmin .ssh/authorized_keys 0600`), and the login works again.

## What the first attempt showed

The first time this drill ran, re-running the playbook did **not** fix it:
`changed=0`, and the file stayed at 0666. `ansible.posix.authorized_key` manages
the *content* of the file and does not reset the mode of an existing file whose
content is already correct. The role therefore relied on a module guarantee that
does not exist.

The role now has an explicit `ansible.builtin.file` task that enforces `0700` on
`~/.ssh` and `0600` on `authorized_keys`. That is why the clean run above
reports `changed=1`.

**Lesson.** "Ansible will fix drift" is only true for the properties a task
actually manages. Breaking things on purpose is how you find out which ones.
